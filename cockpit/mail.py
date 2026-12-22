"""Reading the mailbox (milestone 7). READ ONLY, enforced twice:

1. in code: the IMAP connection is wrapped in `NurLesen`, which lets through exactly login, EXAMINE (select with
   readonly=True), UID SEARCH, UID FETCH of headers / sizes / BODY.PEEK, the response lookup and logout. Anything
   else (STORE, COPY, MOVE, EXPUNGE, APPEND, a FETCH of BODY[] that would set \\Seen ...) raises before it is sent;
2. in the tests: tests/test_guards.py checks this file's source for every writing IMAP command and for smtplib.

Which mails are read at all:
- Senders the owner allowed (an address or a @domain in a party's "Mail-Absender", or allowed on the inbox page)
  are fetched in full; the text becomes a document, every PDF/JPEG/PNG/HEIC attachment one more, and they go through
  the inbox's rules and model tiers like an upload.
- Senders the owner chose to ignore (private mail) leave no trace in the cockpit.
- Everyone else: only sender, subject and date are kept, as a line on the inbox page. No body is fetched or stored
  and nothing goes to a model until the owner allows the sender.

The first run reads only mails since a start date (default: 14 days back), not the mailbox's whole history. Server:
Vodafone documents imap.vodafonemail.de, port 993, SSL, with a separate e-mail/IMAP password (vodafone.de/hilfe/
email/einrichten.html, read 02.12.2026). The password lives in the secret store (`imap_password`), never here.
"""
from __future__ import annotations

import email
import hashlib
import html
import imaplib
import json
import re
import ssl
from dataclasses import dataclass
from datetime import date, timedelta
from email import policy
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from . import audit, paths, secretstore
from . import db as DB
from . import eingang as E

BERLIN = ZoneInfo("Europe/Berlin")
MAX_MAILS = 200
MAX_GROESSE = 25 * 1024 * 1024
MAX_TEXT = 20000
ANHANG_TYPEN = {"application/pdf", "image/jpeg", "image/png", "image/heic", "image/heif"}
HEADER_FETCH = "(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])"
BODY_FETCH = "(BODY.PEEK[])"


class MailFehler(RuntimeError):
    pass


class NurLesen:
    """The only door to the IMAP connection. Lets through reading commands only."""

    ERLAUBT_FETCH = (HEADER_FETCH, BODY_FETCH)

    def __init__(self, imap):
        self._imap = imap

    def login(self, user: str, password: str):
        return self._imap.login(user, password)

    def select(self, ordner: str, readonly: bool = False):
        if readonly is not True:
            raise MailFehler("nur EXAMINE (readonly) ist erlaubt")
        return self._imap.select(ordner, readonly=True)

    def uid(self, command: str, *args):
        cmd = command.upper()
        if cmd == "SEARCH":
            return self._imap.uid("SEARCH", *args)
        if cmd == "FETCH" and len(args) == 2 and args[1] in self.ERLAUBT_FETCH:
            return self._imap.uid("FETCH", *args)
        raise MailFehler(f"IMAP-Befehl nicht erlaubt: UID {cmd} {args[1:] if len(args) > 1 else ''}")

    def response(self, code: str):
        return self._imap.response(code)

    def logout(self):
        try:
            return self._imap.logout()
        except Exception:
            return None


@dataclass
class Konfig:
    host: str = "imap.vodafonemail.de"
    port: int = 993
    user: str = ""
    ordner: str = "INBOX"
    ab: str = ""                      # first day to read on the very first run


def konfig(con) -> Optional[Konfig]:
    r = con.execute("SELECT value_json FROM settings WHERE key='mail'").fetchone()
    return Konfig(**json.loads(r[0])) if r else None


def konfig_setzen(con, k: Konfig) -> None:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", k.user or ""):
        raise MailFehler("Benutzer muss eine Mail-Adresse sein")
    with DB.tx(con):
        con.execute("INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES ('mail', ?, ?)",
                    (json.dumps(k.__dict__), DB.now_utc()))
        audit.log(con, "mail_konfig", actor=audit.OWNER, note=f"{k.host}:{k.port} {k.ordner}")


# ── senders ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _muster_aus_parteien(con) -> set[str]:
    out = set()
    for (raw,) in con.execute("SELECT absender FROM partei WHERE archiviert_am IS NULL AND absender IS NOT NULL"):
        for t in re.split(r"[,;\s]+", raw or ""):
            t = t.strip().lower()
            if not t:
                continue
            out.add(t if "@" in t else "@" + t)
    return out


def entscheidung(con, adresse: str) -> Optional[str]:
    """'zulassen', 'ignorieren' or None (unknown). An exact address beats a @domain."""
    a = (adresse or "").strip().lower()
    dom = "@" + a.split("@", 1)[1] if "@" in a else ""
    rows = dict(con.execute("SELECT lower(muster), entscheidung FROM mail_absender").fetchall())
    if a in rows:
        return rows[a]
    parteien = _muster_aus_parteien(con)
    if a in parteien:
        return "zulassen"
    if dom in rows:
        return rows[dom]
    if dom and dom in parteien:
        return "zulassen"
    return None


def absender_entscheiden(con, muster: str, wahl: str, actor: str = audit.OWNER) -> int:
    """The owner allows or ignores an address or @domain. Waiting header lines that match are updated: allowed ones
    are fetched in full on the next run; ignored ones are deleted (private mail leaves no trace). Returns the count."""
    m = (muster or "").strip().lower()
    if wahl not in ("zulassen", "ignorieren") or not re.fullmatch(r"(?:[^@\s]+)?@[^@\s]+\.[^@\s]+", m):
        raise MailFehler("Adresse (name@domain) oder @domain angeben")
    with DB.tx(con):
        con.execute("INSERT OR REPLACE INTO mail_absender(muster, entscheidung, created_at) VALUES (?,?,?)",
                    (m, wahl, DB.now_utc()))
        rows = con.execute("SELECT id, absender FROM mail WHERE status='unbekannt'").fetchall()
        treffer = [r["id"] for r in rows if (r["absender"] or "").lower() == m or
                   (m.startswith("@") and (r["absender"] or "").lower().endswith(m))]
        for mid in treffer:
            if wahl == "zulassen":
                con.execute("UPDATE mail SET status='zugelassen', updated_at=? WHERE id=?", (DB.now_utc(), mid))
            else:
                con.execute("DELETE FROM mail WHERE id=?", (mid,))
        audit.log(con, "mail_absender", actor=actor, note=f"{wahl}: {m} ({len(treffer)} wartende)")
    return len(treffer)


def unbekannte(con) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT id, absender, absender_name, betreff, datum FROM mail "
                                         "WHERE status='unbekannt' ORDER BY datum DESC, id DESC")]


# ── parsing ────────────────────────────────────────────────────────────────────────────────────────────────────────

class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table", "section"}

    def __init__(self):
        super().__init__()
        self.out, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def html_zu_text(s: str) -> str:
    p = _Text()
    try:
        p.feed(s)
        p.close()
        txt = html.unescape("".join(p.out))
    except Exception:
        txt = re.sub(r"<[^>]+>", " ", s)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in txt.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _datum(raw: Optional[str]) -> Optional[str]:
    try:
        d = parsedate_to_datetime(raw) if raw else None
    except (TypeError, ValueError):
        d = None
    if d is None:
        return None
    if d.tzinfo is not None:
        d = d.astimezone(BERLIN)
    return d.date().isoformat()


@dataclass
class Kopf:
    message_id: str
    absender: str
    absender_name: str
    betreff: str
    datum: Optional[str]
    groesse: int


def kopf_aus(header_bytes: bytes, groesse: int) -> Kopf:
    msg = email.message_from_bytes(header_bytes, policy=policy.default)
    try:
        addrs = msg["From"].addresses if msg["From"] else ()
    except Exception:
        addrs = ()
    addr = addrs[0].addr_spec.lower() if addrs else ""
    name = addrs[0].display_name if addrs else ""
    mid = (msg.get("Message-ID") or "").strip()
    if not mid:
        mid = "ohne-id:" + hashlib.sha256(header_bytes).hexdigest()[:32]
    return Kopf(mid[:300], addr[:200], (name or "")[:200], str(msg.get("Subject") or "")[:300], _datum(msg.get("Date")),
                groesse)


def text_und_anhaenge(raw: bytes) -> tuple[str, list[tuple[str, bytes]]]:
    msg = email.message_from_bytes(raw, policy=policy.default)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        try:
            content = body.get_content()
        except Exception:
            content = ""
        text = html_zu_text(content) if body.get_content_type() == "text/html" else str(content)
    anh = []
    for part in msg.iter_attachments():
        if part.get_content_type() in ANHANG_TYPEN:
            data = part.get_payload(decode=True) or b""
            if data:
                anh.append((part.get_filename() or "anhang", data))
    return text.strip()[:MAX_TEXT], anh


def _uids(data) -> list[int]:
    raw = data[0] if data else b""
    return sorted(int(x) for x in (raw or b"").split() if x.isdigit())


def _fetch_teile(data) -> tuple[bytes, int]:
    """(literal bytes, RFC822.SIZE) from an imaplib FETCH response."""
    lit, size = b"", 0
    for item in data or []:
        if isinstance(item, tuple):
            meta = item[0].decode("ascii", "replace") if isinstance(item[0], bytes) else str(item[0])
            m = re.search(r"RFC822\.SIZE (\d+)", meta)
            if m:
                size = int(m.group(1))
            lit = item[1] or b""
    return lit, size


# ── one run ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _imap_echt(k: Konfig):
    return imaplib.IMAP4_SSL(k.host, k.port, ssl_context=ssl.create_default_context(), timeout=60)


def abrufen(lay: paths.Layout, verbinden: Optional[Callable] = None, heute: Optional[date] = None) -> dict:
    """One read-only pass over the folder. Returns counts and the new document ids (for the inbox pipeline)."""
    heute = heute or date.today()
    out = {"neu": 0, "unbekannt": 0, "ignoriert": 0, "dokumente": [], "zu_gross": 0}
    with DB.session(lay) as con:
        k = konfig(con)
        if k is None:
            raise MailFehler("Postfach nicht eingerichtet (python -m cockpit mail-einrichten)")
        demo_box = verbinden is None and lay.kind == "demo"     # a demo folder never opens a network connection
        if demo_box:
            from .samples.postfach_demo import demo_postfach
            verbinden = lambda _k: demo_postfach()            # noqa: E731
        pw = "demo-passwort" if demo_box else secretstore.get(secretstore.IMAP_PASSWORD)
        if not pw:
            raise MailFehler("kein IMAP-Passwort im Tresor (python -m cockpit set-secret imap_password)")
        sync = con.execute("SELECT * FROM mail_sync WHERE ordner=?", (k.ordner,)).fetchone()
        imap = NurLesen((verbinden or _imap_echt)(k))
        try:
            try:
                imap.login(k.user, pw)
            except Exception as e:
                raise MailFehler(f"Anmeldung am Postfach fehlgeschlagen ({type(e).__name__})") from None
            typ, _ = imap.select(k.ordner, readonly=True)
            if typ != "OK":
                raise MailFehler(f"Ordner {k.ordner} nicht lesbar")
            uv_raw = imap.response("UIDVALIDITY")[1]
            uidvalidity = int(uv_raw[0]) if uv_raw and uv_raw[0] else 0
            letzte = sync["letzte_uid"] if sync and sync["uidvalidity"] == uidvalidity else 0
            if letzte:
                typ, data = imap.uid("SEARCH", None, f"UID {letzte + 1}:*")
            else:
                ab = date.fromisoformat(k.ab) if k.ab else heute - timedelta(days=14)
                typ, data = imap.uid("SEARCH", None, f"SINCE {ab.strftime('%d-%b-%Y')}")
            uids = [u for u in _uids(data) if u > letzte][:MAX_MAILS]
            for uid in uids:
                _eine(con, lay, imap, k, uidvalidity, uid, out)
            # mails whose sender was allowed since the last run
            for r in con.execute("SELECT * FROM mail WHERE status='zugelassen' AND dokument_id IS NULL AND "
                                 "uidvalidity=? AND ordner=?", (uidvalidity, k.ordner)).fetchall():
                _voll(con, lay, imap, r["id"], r["uid"], out)
            neue_letzte = max([letzte] + uids)
            with DB.tx(con):
                con.execute("INSERT INTO mail_sync(ordner, uidvalidity, letzte_uid, letzter_lauf, letzter_fehler) "
                            "VALUES (?,?,?,?,NULL) ON CONFLICT(ordner) DO UPDATE SET uidvalidity=excluded.uidvalidity, "
                            "letzte_uid=excluded.letzte_uid, letzter_lauf=excluded.letzter_lauf, letzter_fehler=NULL",
                            (k.ordner, uidvalidity, neue_letzte, DB.now_utc()))
        except MailFehler as e:
            _fehler(con, k.ordner, str(e))
            raise
        except Exception as e:                            # network, protocol: noted, retried by the next run
            _fehler(con, k.ordner, f"{type(e).__name__}: {e}")
            raise MailFehler(f"Abruf fehlgeschlagen ({type(e).__name__})") from None
        finally:
            imap.logout()
    return out


def _fehler(con, ordner: str, msg: str) -> None:
    with DB.tx(con):
        con.execute("INSERT INTO mail_sync(ordner, letzter_lauf, letzter_fehler) VALUES (?,?,?) ON CONFLICT(ordner) "
                    "DO UPDATE SET letzter_lauf=excluded.letzter_lauf, letzter_fehler=excluded.letzter_fehler",
                    (ordner, DB.now_utc(), msg[:300]))


def _eine(con, lay, imap: NurLesen, k: Konfig, uidvalidity: int, uid: int, out: dict) -> None:
    typ, data = imap.uid("FETCH", str(uid), HEADER_FETCH)
    hdr, size = _fetch_teile(data)
    kopf = kopf_aus(hdr, size)
    if con.execute("SELECT 1 FROM mail WHERE message_id=?", (kopf.message_id,)).fetchone():
        return
    wahl = entscheidung(con, kopf.absender)
    if wahl == "ignorieren":
        out["ignoriert"] += 1
        return                                            # private: nothing is kept
    status = "unbekannt" if wahl is None else ("zu_gross" if size > MAX_GROESSE else "zugelassen")
    now = DB.now_utc()
    with DB.tx(con):
        mid = con.execute("INSERT INTO mail(message_id, uidvalidity, uid, ordner, absender, absender_name, betreff, "
                          "datum, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (kopf.message_id, uidvalidity, uid, k.ordner, kopf.absender, kopf.absender_name,
                           kopf.betreff, kopf.datum, status, now, now)).lastrowid
    if status == "unbekannt":
        out["unbekannt"] += 1
    elif status == "zu_gross":
        out["zu_gross"] += 1
    else:
        _voll(con, lay, imap, mid, uid, out)


def _voll(con, lay, imap: NurLesen, mid: int, uid: int, out: dict) -> None:
    m = con.execute("SELECT * FROM mail WHERE id=?", (mid,)).fetchone()
    typ, data = imap.uid("FETCH", str(uid), BODY_FETCH)
    raw, _ = _fetch_teile(data)
    if not raw:
        return
    text, anhaenge = text_und_anhaenge(raw)
    kopfzeilen = (f"Von: {m['absender_name'] + ' ' if m['absender_name'] else ''}<{m['absender']}>\n"
                  f"Betreff: {m['betreff'] or ''}\nDatum: {m['datum'] or ''}\n\n")
    erfasst = m["datum"] or date.today().isoformat()
    did = E.notiz(con, kopfzeilen + (text or "(ohne Text)"), erfasst, max_len=MAX_TEXT + 1000)
    docs = [did]
    for name, data_a in anhaenge:
        try:
            aid, created = E.aufnehmen(con, lay, data_a, name, erfasst=erfasst)
            if created:
                docs.append(aid)
        except E.EingangFehler:
            continue
    with DB.tx(con):
        for d in docs:
            con.execute("UPDATE dokument SET quelle='mail', mail_id=? WHERE id=?", (mid, d))
        con.execute("UPDATE mail SET status='verarbeitet', dokument_id=?, anhaenge=?, updated_at=? WHERE id=?",
                    (did, len(docs) - 1, DB.now_utc(), mid))
        audit.log(con, "mail_gelesen", tbl="mail", row_id=mid, note=f"{len(docs) - 1} Anhang/Anhänge")
    out["neu"] += 1
    out["dokumente"] += docs


def status(con) -> dict:
    k = konfig(con)
    s = con.execute("SELECT * FROM mail_sync ORDER BY letzter_lauf DESC LIMIT 1").fetchone()
    return {"eingerichtet": k is not None, "user": k.user if k else "", "host": k.host if k else "",
            "letzter_lauf": s["letzter_lauf"] if s else None, "letzter_fehler": s["letzter_fehler"] if s else None,
            "passwort": secretstore.source(secretstore.IMAP_PASSWORD) != "none",
            "unbekannt": con.execute("SELECT count(*) FROM mail WHERE status='unbekannt'").fetchone()[0]}
