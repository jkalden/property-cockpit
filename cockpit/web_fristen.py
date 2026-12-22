"""Pages for deadlines, tasks, appointments and scheduled runs (milestone 3), the calendar feed, and the signed hook
n8n calls."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from . import audit, fristen, jobs, paths
from . import db as DB
from . import mieten as M
from . import stammdaten as S

ICS_TAGE = 400


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _setting(con, key: str):
    r = con.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r[0]) if r else None


def _set(con, key: str, value) -> None:
    with DB.tx(con):
        con.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE "
                    "SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                    (key, json.dumps(value), DB.now_utc()))


def ablauf_hinweise(con) -> list[S.Hinweis]:
    from . import markt
    out = []
    for j in jobs.status(con):
        if j["ueberfaellig"]:
            seit = j["letzter_ok"]["start"][:16].replace("T", " ") if j["letzter_ok"] else "noch nie"
            out.append(S.Hinweis(f"Ablauf „{j['titel']}“ überfällig (zuletzt erfolgreich: {seit}); "
                                 "n8n prüfen oder von Hand starten", "/betrieb"))
    return out + markt.hinweise(con)


def tagesuebersicht(con, heute: date | None = None) -> str:
    """The daily summary n8n sends to the phone: counts only, no amounts, no names, no document text (PLAN M12)."""
    from . import vertraege as V
    heute = heute or date.today()
    k = fristen.kalender(con, heute, heute + timedelta(days=7), offen_nur=True)
    ueber = sum(1 for e in k if e.ueberfaellig)
    karten = con.execute("SELECT count(*) FROM eingang WHERE status='offen'").fetchone()[0]
    mieten = len(M.hinweise(con))
    pruef = con.execute("SELECT count(*) FROM pruefpunkt WHERE erledigt_am IS NULL AND archiviert_am IS NULL"
                        ).fetchone()[0] + len(S.hinweise(con)) + len(V.hinweise(con))
    ablaeufe = len(ablauf_hinweise(con))
    zeilen = [f"Cockpit {heute:%d.%m.%Y}",
              f"Fristen und Termine in 7 Tagen: {len(k)}" + (f", davon überfällig: {ueber}" if ueber else ""),
              f"Karten im Eingang: {karten}",
              f"Hinweise zu Mieten: {mieten}",
              f"Prüfliste: {pruef}"]
    if ablaeufe:
        zeilen.append(f"Abläufe mit Warnung: {ablaeufe}")
    return "\n".join(zeilen)


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    def _monate(con, tage: int, vor_start: bool) -> tuple[dict, date]:
        heute = date.today()
        start = fristen.verfolgt_ab(con)
        monate: dict[str, list] = {}
        for e in fristen.kalender(con, heute, heute + timedelta(days=tage), vor_start=vor_start):
            if e.frist and e.frist.datum_gesetzlich < start and not e.frist.verschoben:
                key = "Vor Beginn der Verfolgung"
            else:
                key = "Überfällig" if e.ueberfaellig else e.datum.strftime("%m/%Y")
            monate.setdefault(key, []).append(e)
        return monate, start

    @app.get("/kalender")
    def kalender(request: Request, tage: int = 60, vorher: int = 0):
        tage = max(7, min(tage, 400))
        with DB.session(lay) as con:
            monate, start = _monate(con, tage, bool(vorher))
        return page(request, "kalender.html", monate=monate, tage=tage, heute=date.today(), errors={},
                    start=start, vorher=bool(vorher))

    @app.post("/fristen/aktion")
    async def frist_aktion(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                fristen.setzen(con, f.get("schluessel", ""), f.get("status", "offen"), f.get("grund", ""),
                               f.get("verschoben_auf", ""))
            except S.Invalid as e:
                monate, start = _monate(con, 60, True)
                return page(request, "kalender.html", status_code=422, monate=monate, tage=60, heute=date.today(),
                            errors=e.errors, start=start, vorher=True)
        return RedirectResponse("/kalender" + ("?vorher=1" if f.get("vorher") else ""), status_code=303)

    @app.get("/aufgaben")
    def aufgaben(request: Request):
        with DB.session(lay) as con:
            offen = S.rows(con, S.ENTITIES["aufgabe"], where="status='offen'")
            erledigt = S.rows(con, S.ENTITIES["aufgabe"], where="status<>'offen'")[:20]
        return page(request, "aufgaben.html", offen=offen, erledigt=erledigt, heute=date.today().isoformat(),
                    errors={}, values={})

    @app.post("/aufgaben")
    async def aufgabe_neu(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                S.create(con, "aufgabe", {"titel": f.get("titel", ""), "faellig_am": f.get("faellig_am", ""),
                                          "beschreibung": f.get("beschreibung", ""), "status": "offen"})
            except S.Invalid as e:
                return page(request, "aufgaben.html", status_code=422,
                            offen=S.rows(con, S.ENTITIES["aufgabe"], where="status='offen'"), erledigt=[],
                            heute=date.today().isoformat(), errors=e.errors, values=f)
        return RedirectResponse("/aufgaben", status_code=303)

    @app.post("/aufgabe/{rid}/erledigt")
    def aufgabe_erledigt(request: Request, rid: int):
        with DB.session(lay) as con:
            if S.get(con, S.ENTITIES["aufgabe"], rid) is None:
                raise HTTPException(404)
            S.update(con, "aufgabe", rid, {"status": "erledigt"})
            with DB.tx(con):
                con.execute("UPDATE aufgabe SET erledigt_am=? WHERE id=?", (date.today().isoformat(), rid))
        return RedirectResponse("/aufgaben", status_code=303)

    # ── calendar feed ─────────────────────────────────────────────────────────────────────────────────────────────
    def _ics(con) -> Response:
        heute = date.today()
        body = fristen.ics(fristen.kalender(con, heute - timedelta(days=30), heute + timedelta(days=ICS_TAGE)),
                           datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        return Response(body, media_type="text/calendar; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="cockpit.ics"'})

    @app.get("/kalender.ics")
    def kalender_ics(request: Request):
        with DB.session(lay) as con:
            return _ics(con)

    @app.get("/kalender/abo/{token}.ics")
    def kalender_abo(request: Request, token: str):
        with DB.session(lay) as con:
            stored = _setting(con, "kalender_token_hash")
            if not stored or not secrets.compare_digest(stored, _token_hash(token)):
                raise HTTPException(404)
            return _ics(con)

    # ── operations ────────────────────────────────────────────────────────────────────────────────────────────────
    def _betrieb(request, con, neues_abo: str = "", status_code: int = 200, meldung: str = ""):
        base = str(request.base_url).rstrip("/")
        if request.headers.get("tailscale-user-login") and base.startswith("http://"):
            base = "https://" + base[len("http://"):].split(":")[0]          # the address the phone uses
        return page(request, "betrieb.html", status_code=status_code, jobs=jobs.status(con),
                    sicherheit=request.app.state.sicherheit(con),
                    abo=bool(_setting(con, "kalender_token_hash")),
                    abo_url=f"{base}/kalender/abo/{neues_abo}.ics" if neues_abo else "",
                    zieltag=fristen._zieltag(con), fristen_ab=fristen.verfolgt_ab(con).isoformat(),
                    mieten_ab=M.verfolgt_ab(con),
                    meldung=meldung)

    @app.post("/betrieb/mieten-ab")
    async def mieten_ab(request: Request):
        f = await form_of(request)
        raw = (f.get("mieten_ab") or "").strip()[:7]
        with DB.session(lay) as con:
            try:
                M._check_monat(raw)
            except S.Invalid:
                return _betrieb(request, con, status_code=422, meldung="Mieten prüfen ab: Monat als JJJJ-MM")
            _set(con, "mieten_ab", raw)
            audit.log(con, "einstellung", actor=audit.OWNER, note=f"mieten_ab={raw}")
        return RedirectResponse("/betrieb", status_code=303)

    @app.post("/betrieb/fristen-ab")
    async def fristen_ab(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                d = S.parse_date(f.get("fristen_ab", ""))
            except ValueError:
                return _betrieb(request, con, status_code=422, meldung="Fristen verfolgen ab: kein gültiges Datum")
            _set(con, "fristen_ab", d)
            audit.log(con, "einstellung", actor=audit.OWNER, note=f"fristen_ab={d}")
        return RedirectResponse("/betrieb", status_code=303)

    @app.get("/betrieb")
    def betrieb(request: Request, lauf: int = 0):
        with DB.session(lay) as con:
            meldung = ""
            if lauf:
                r = con.execute("SELECT * FROM job_lauf WHERE id=?", (lauf,)).fetchone()
                if r is not None and r["job"] in jobs.JOBS:
                    meldung = f"{jobs.JOBS[r['job']].titel}: " + (r["ergebnis"] if r["ok"] else
                                                                  f"Fehler – {r['fehler']}")
            return _betrieb(request, con, meldung=meldung)

    @app.post("/betrieb/ablauf/{name}")
    def ablauf(request: Request, name: str):
        if name not in jobs.JOBS:
            raise HTTPException(404)
        jobs.run(lay, name, "knopf")
        with DB.session(lay) as con:
            lauf = con.execute("SELECT max(id) FROM job_lauf WHERE job=?", (name,)).fetchone()[0]
        return RedirectResponse(f"/betrieb?lauf={lauf}", status_code=303)

    @app.post("/betrieb/kalender-abo")
    def kalender_abo_neu(request: Request):
        token = secrets.token_urlsafe(32)
        with DB.session(lay) as con:
            _set(con, "kalender_token_hash", _token_hash(token))
            audit.log(con, "kalender_abo_neu", actor=audit.OWNER)
            return _betrieb(request, con, neues_abo=token)

    @app.post("/betrieb/zieltag")
    async def zieltag(request: Request):
        f = await form_of(request)
        raw = (f.get("zieltag") or "").strip()
        with DB.session(lay) as con:
            if not raw.isdigit() or not 1 <= int(raw) <= 9:
                return _betrieb(request, con, status_code=422, meldung="Zieltag: eine Zahl von 1 bis 9")
            _set(con, "ustva_zieltag", int(raw))
            audit.log(con, "einstellung", actor=audit.OWNER, note=f"ustva_zieltag={int(raw)}")
        return RedirectResponse("/betrieb", status_code=303)

    # ── the signed hook for n8n ───────────────────────────────────────────────────────────────────────────────────
    @app.post("/api/hooks/job/{name}")
    def hook(request: Request, name: str):
        with DB.session(lay) as con:
            try:
                jobs.check_hook(con, name, request.headers.get("x-cockpit-timestamp", ""),
                                request.headers.get("x-cockpit-signature", ""))
            except jobs.HookRefused as e:
                return JSONResponse({"detail": e.detail}, status_code=e.status)
        res = jobs.run(lay, name, "n8n")
        return JSONResponse({"ok": res["ok"], "ergebnis": res["ergebnis"]}, status_code=200 if res["ok"] else 500)

    @app.post("/api/hooks/tagesuebersicht")
    def hook_tagesuebersicht(request: Request):
        ts = request.headers.get("x-cockpit-timestamp", "")
        with DB.session(lay) as con:
            try:
                jobs.check_signed(con, f"{ts}.tagesuebersicht".encode("utf-8"), ts,
                                  request.headers.get("x-cockpit-signature", ""))
            except jobs.HookRefused as e:
                return JSONResponse({"detail": e.detail}, status_code=e.status)
            text = tagesuebersicht(con)
            audit.log(con, "tagesuebersicht", actor=audit.SYSTEM, note="an n8n geliefert")
        return JSONResponse({"text": text})
