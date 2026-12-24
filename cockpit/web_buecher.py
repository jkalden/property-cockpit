"""Pages for the books and the VAT pre-return drafts (milestone 9)."""
from __future__ import annotations

import json
from datetime import date
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import buecher as B
from . import db as DB
from . import paths
from . import stammdaten as S
from . import ustva as U
from . import vertraege as V


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    common = {"euro": V.euro, "steuer_text": B.STEUER_TEXT, "vst_text": B.VST_TEXT}

    @app.get("/buecher")
    def buecher(request: Request, rt: int = 0, storniert: int = 0):
        with DB.session(lay) as con:
            rts = [(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["rechtstraeger"])]
            return page(request, "buecher.html", rows=B.liste(con, rechtstraeger_id=rt or None,
                                                              storniert=bool(storniert)),
                        fragen=B.fragen(con), rts=rts, rt=rt, storniert=storniert, **common)

    def _beleg_seite(request, con, bid: int, errors=None, werte=None, status_code=200):
        b = con.execute("SELECT b.*, r.kuerzel AS rt, o.kuerzel AS objekt FROM beleg b LEFT JOIN rechtstraeger r ON "
                        "r.id=b.rechtstraeger_id LEFT JOIN objekt o ON o.id=b.objekt_id WHERE b.id=?",
                        (bid,)).fetchone()
        if b is None:
            raise HTTPException(404)
        b = dict(b)
        b["ust"] = json.loads(b["ust_json"] or "[]")
        buchung = con.execute("SELECT * FROM buchung WHERE schluessel=? AND storniert_am IS NULL",
                              (f"beleg:{bid}",)).fetchone()
        antworten = [dict(r) for r in con.execute("SELECT * FROM vorsteuer_anteil WHERE beleg_id=? ORDER BY id DESC",
                                                  (bid,))]
        return page(request, "buecher_beleg.html", status_code=status_code, b=b,
                    buchung=dict(buchung) if buchung else None, antworten=antworten, errors=errors or {},
                    werte=werte or {}, kandidaten=B.zahlung_kandidaten(con, bid),
                    ustva=U.faelle_mit_beleg(con, bid) if b["storniert_am"] else [], **common)

    @app.get("/buecher/beleg/{bid}")
    def beleg(request: Request, bid: int):
        with DB.session(lay) as con:
            return _beleg_seite(request, con, bid)

    @app.post("/buecher/beleg/{bid}/vorsteuer")
    async def vorsteuer(request: Request, bid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                B.vorsteuer_anteil(con, bid, f.get("prozent", ""), f.get("begruendung", ""))
            except S.Invalid as e:
                return _beleg_seite(request, con, bid, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/buecher/beleg/{bid}", status_code=303)

    @app.post("/buecher/beleg/{bid}/bezahlt")
    async def bezahlt(request: Request, bid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                uid = f.get("umsatz_id", "")
                B.zahlung_setzen(con, bid, f.get("bezahlt_am", ""), int(uid) if uid.isdigit() else None)
            except S.Invalid as e:
                return _beleg_seite(request, con, bid, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/buecher/beleg/{bid}", status_code=303)

    @app.post("/buecher/beleg/{bid}/storno")
    async def beleg_storno(request: Request, bid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                B.beleg_stornieren(con, bid, f.get("grund", ""))
            except S.Invalid as e:
                return _beleg_seite(request, con, bid, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/buecher/beleg/{bid}", status_code=303)

    @app.get("/ustva")
    def ustva(request: Request):
        with DB.session(lay) as con:
            return page(request, "ustva.html", konten=U.uebersicht(con), **common)

    def _entwurf_seite(request, con, skid: int, zeitraum: str, fehler: str = "", meldung: str = "",
                       status_code: int = 200):
        try:
            e = U.entwurf(con, skid, zeitraum)
        except U.UstvaFehler as ex:
            raise HTTPException(404, str(ex))
        fall = U.aktueller_fall(con, skid, zeitraum)
        gespeichert = U.gespeicherte_werte(con, fall["id"]) if fall else []
        geaendert = bool(fall) and e.fertig and fall["werte_hash"] != e.hash()
        return page(request, "ustva_entwurf.html", status_code=status_code, e=e, fall=fall, gespeichert=gespeichert,
                    geaendert=geaendert, faelle=U.faelle(con, skid, zeitraum), fehler=fehler, meldung=meldung,
                    heute=date.today().isoformat(), **common)

    @app.get("/ustva/{skid}/{zeitraum}")
    def entwurf(request: Request, skid: int, zeitraum: str, ok: str = ""):
        meldung = {"bestaetigt": "Bestätigt. Jetzt das Blatt abtippen und danach als übermittelt markieren.",
                   "uebermittelt": "Als übermittelt markiert."}.get(ok, "")
        with DB.session(lay) as con:
            return _entwurf_seite(request, con, skid, zeitraum, meldung=meldung)

    @app.post("/ustva/{skid}/{zeitraum}/bestaetigen")
    def bestaetigen(request: Request, skid: int, zeitraum: str):
        with DB.session(lay) as con:
            try:
                U.bestaetigen(con, skid, zeitraum)
            except U.UstvaFehler as e:
                return _entwurf_seite(request, con, skid, zeitraum, fehler=str(e), status_code=422)
        return RedirectResponse(f"/ustva/{skid}/{zeitraum}?ok=bestaetigt", status_code=303)

    @app.post("/ustva/{skid}/{zeitraum}/svz")
    async def svz(request: Request, skid: int, zeitraum: str):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                U.sondervorauszahlung_setzen(con, skid, int(zeitraum[:4]), f.get("svz", ""))
            except (S.Invalid, ValueError) as e:
                msg = next(iter(e.errors.values())) if isinstance(e, S.Invalid) else "ungültiger Zeitraum"
                return _entwurf_seite(request, con, skid, zeitraum, fehler=msg, status_code=422)
        return RedirectResponse(f"/ustva/{skid}/{zeitraum}", status_code=303)

    @app.post("/ustva/{skid}/{zeitraum}/uebermittelt")
    async def uebermittelt(request: Request, skid: int, zeitraum: str):
        f = await form_of(request)
        with DB.session(lay) as con:
            fall = U.aktueller_fall(con, skid, zeitraum)
            try:
                if fall is None:
                    raise S.Invalid({"am": "erst bestätigen"})
                U.als_uebermittelt(con, fall["id"], f.get("am", ""))
            except S.Invalid as e:
                return _entwurf_seite(request, con, skid, zeitraum, fehler=next(iter(e.errors.values())),
                                      status_code=422)
        return RedirectResponse(f"/ustva/{skid}/{zeitraum}?ok=uebermittelt", status_code=303)

    @app.get("/ustva/{skid}/{zeitraum}/blatt")
    def blatt(request: Request, skid: int, zeitraum: str):
        with DB.session(lay) as con:
            fall = U.aktueller_fall(con, skid, zeitraum)
            if fall is None:
                raise HTTPException(404, "erst bestätigen")
            sk = U._steuerkonto(con, skid)
            return page(request, "ustva_blatt.html", fall=fall, sk=sk, werte=U.gespeicherte_werte(con, fall["id"]),
                        **common)
