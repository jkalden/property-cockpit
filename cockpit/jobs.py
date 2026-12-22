"""Recurring runs ("Abläufe"). n8n is the clock: it triggers a run through the signed hook below; the app runs it
with its own secrets. n8n never sees a bank, mail or tax credential (PLAN.md section 1.3).

Safety net: every run is recorded in `job_lauf`. If a run is overdue (no successful run within 1.5 x its interval),
the start page and the review list say so, and every run can also be started with a button in the app.

The hook (`POST /api/hooks/job/<name>`) needs no session and no Origin, because the request is authenticated by an
HMAC-SHA256 signature instead:

    X-Cockpit-Timestamp: <unix seconds, within 5 minutes of the server clock>
    X-Cockpit-Signature: sha256=<hex HMAC of "<timestamp>.<name>" with the webhook secret>

Checked in this order: no secret configured -> 404; stale timestamp -> 401; bad signature (constant-time) -> 401;
signature seen before -> 409; unknown run -> 404.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from . import audit, paths, secretstore
from . import backup as BK
from . import db as DB

MAX_SKEW = 300


@dataclass(frozen=True)
class Job:
    name: str
    titel: str
    intervall_h: int
    fn: Callable[[paths.Layout], str]


def _fristen(lay: paths.Layout) -> str:
    from . import fristen
    heute = date.today()
    with DB.session(lay) as con:
        k = fristen.kalender(con, heute, heute + timedelta(days=14), offen_nur=True)
    ueber = sum(1 for e in k if e.ueberfaellig)
    return f"{len(k)} Einträge in den nächsten 14 Tagen, davon {ueber} überfällig"


def _backup(lay: paths.Layout) -> str:
    target = os.environ.get("COCKPIT_BACKUP_DIR")
    if not target:
        raise RuntimeError("COCKPIT_BACKUP_DIR ist nicht gesetzt")
    out = BK.create(lay, Path(target), BK.passphrase())
    return f"{out.name}, {out.stat().st_size} Bytes"


def _eingang(lay: paths.Layout) -> str:
    from . import vorschlag
    res = vorschlag.verarbeiten(lay)
    return f"{res['karten']} Vorschlag/Vorschläge, {res['fehler']} Fehler, {res['kosten_usd']:.4f} USD"


def _mail(lay: paths.Layout) -> str:
    from . import mail, vorschlag
    res = mail.abrufen(lay)
    v = vorschlag.verarbeiten(lay, res["dokumente"]) if res["dokumente"] else {"karten": 0}
    return (f"{res['neu']} Mail(s) gelesen, {res['unbekannt']} von unbekannten Absendern (nur Kopfzeile), "
            f"{v['karten']} Vorschlag/Vorschläge")


def _bank(lay: paths.Layout) -> str:
    from . import bank
    return bank.job(lay)


JOBS: dict[str, Job] = {j.name: j for j in (
    Job("fristen", "Fristen neu berechnen", 24, _fristen),
    Job("backup", "Verschlüsseltes Backup", 24, _backup),
    Job("eingang", "Eingang verarbeiten", 6, _eingang),
    Job("mail", "Postfach lesen", 1, _mail),
    Job("bank", "Kontoumsätze abrufen", 12, _bank),
)}


def aktiv(con) -> list[Job]:
    """Runs that apply here: the mail run only once a mailbox is set up, the bank run once a bank login is."""
    has_mail = con.execute("SELECT 1 FROM settings WHERE key='mail'").fetchone() is not None
    has_bank = con.execute("SELECT 1 FROM settings WHERE key LIKE 'bank:%'").fetchone() is not None
    return [j for j in JOBS.values() if (j.name != "mail" or has_mail) and (j.name != "bank" or has_bank)]


def run(lay: paths.Layout, name: str, ausloeser: str) -> dict:
    job = JOBS[name]
    start = DB.now_utc()
    with DB.session(lay) as con:
        with DB.tx(con):
            rid = con.execute("INSERT INTO job_lauf(job, ausloeser, start) VALUES (?,?,?)",
                              (name, ausloeser, start)).lastrowid
    ok, ergebnis, fehler = True, "", None
    try:
        ergebnis = job.fn(lay)
    except Exception as e:                       # the run fails; the app does not
        ok, fehler = False, f"{type(e).__name__}: {e}"
        traceback.clear_frames(e.__traceback__)
    with DB.session(lay) as con:
        with DB.tx(con):
            con.execute("UPDATE job_lauf SET ende=?, ok=?, ergebnis=?, fehler=? WHERE id=?",
                        (DB.now_utc(), int(ok), ergebnis, fehler, rid))
            audit.log(con, "ablauf", actor=audit.SYSTEM if ausloeser == "n8n" else audit.OWNER,
                      note=f"{name} ({ausloeser}): {'ok' if ok else 'Fehler'}")
    return {"job": name, "ok": ok, "ergebnis": ergebnis, "fehler": fehler}


def status(con, jetzt: Optional[datetime] = None) -> list[dict]:
    jetzt = jetzt or datetime.now(timezone.utc)
    out = []
    for j in aktiv(con):
        last = con.execute("SELECT * FROM job_lauf WHERE job=? ORDER BY id DESC LIMIT 1", (j.name,)).fetchone()
        last_ok = con.execute("SELECT * FROM job_lauf WHERE job=? AND ok=1 ORDER BY id DESC LIMIT 1",
                              (j.name,)).fetchone()
        last_n8n = con.execute("SELECT start FROM job_lauf WHERE job=? AND ausloeser='n8n' ORDER BY id DESC LIMIT 1",
                               (j.name,)).fetchone()
        faellig = last_ok is None or datetime.fromisoformat(last_ok["start"]) < jetzt - timedelta(
            hours=j.intervall_h * 1.5)
        out.append({"name": j.name, "titel": j.titel, "intervall_h": j.intervall_h,
                    "letzter": dict(last) if last else None, "letzter_ok": dict(last_ok) if last_ok else None,
                    "letzter_n8n": last_n8n[0] if last_n8n else None, "ueberfaellig": faellig})
    return out


# ── the signed hook ────────────────────────────────────────────────────────────────────────────────────────────────

def signature(secret: str, ts: str, name: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), f"{ts}.{name}".encode("utf-8"), hashlib.sha256).hexdigest()


class HookRefused(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def markt_nachricht(ts: str, reihe: str, inhalt: str) -> bytes:
    """What the market delivery signs: "<timestamp>.markt.<series>.<hex SHA-256 of the raw answer>". Signing the hash
    of the content, not the request bytes, keeps the signature valid however n8n serialises the JSON around it; n8n
    computes both with its Crypto node (hash, then HMAC with the secret kept as an n8n credential)."""
    return f"{ts}.markt.{reihe}.{hashlib.sha256(inhalt.encode('utf-8')).hexdigest()}".encode("utf-8")


def check_hook(con, name: str, ts: str, sig: str, now: Optional[float] = None) -> None:
    check_signed(con, f"{ts}.{name}".encode("utf-8"), ts, sig, now)
    if name not in JOBS:
        raise HookRefused(404, "unknown run")


def check_signed(con, nachricht: bytes, ts: str, sig: str, now: Optional[float] = None) -> None:
    """Secret configured, timestamp within MAX_SKEW, HMAC-SHA256 of `nachricht` matches (constant time), signature
    not seen before. Raises HookRefused."""
    secret = secretstore.get(secretstore.WEBHOOK_SECRET)
    if not secret:
        raise HookRefused(404, "not found")
    now = time.time() if now is None else now
    try:
        t = int(ts)
    except (TypeError, ValueError):
        raise HookRefused(401, "bad timestamp")
    if abs(now - t) > MAX_SKEW:
        raise HookRefused(401, "stale timestamp")
    erwartet = "sha256=" + hmac.new(secret.encode("utf-8"), nachricht, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(erwartet, sig or ""):
        raise HookRefused(401, "bad signature")
    digest = hashlib.sha256((sig or "").encode()).hexdigest()
    with DB.tx(con):
        con.execute("DELETE FROM hook_seen WHERE at < ?",
                    ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"),))
        if con.execute("SELECT 1 FROM hook_seen WHERE sig=?", (digest,)).fetchone():
            raise HookRefused(409, "replayed")
        con.execute("INSERT INTO hook_seen(sig, at) VALUES (?,?)", (digest, DB.now_utc()))
