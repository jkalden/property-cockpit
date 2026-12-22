"""Bank pages (milestone 8): logins with their state, balances, "download now", and the TAN step."""
from __future__ import annotations

from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import bank as B
from . import db as DB
from . import paths
from . import stammdaten as S
from . import vertraege as V


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    def _bank(request, fehler: str = "", meldung: str = "", status_code: int = 200):
        with DB.session(lay) as con:
            return page(request, "bank.html", status_code=status_code, zugaenge=B.status(con),
                        hinweise=B.hinweise(con), fehler=fehler, meldung=meldung, euro=V.euro,
                        short_iban=S.short_iban, freigabe_tage=B.FREIGABE_TAGE, demo=lay.kind == "demo")

    def _anzeige(name: str) -> str:
        with DB.session(lay) as con:
            z = B.zugang(con, name)
        return (z.bank or z.name) if z else name

    def _weiter(s: B.Schritt) -> RedirectResponse:
        if s.fertig:
            e = s.ergebnis
            return RedirectResponse(f"/bank?neu={e['neu']}&doppelt={e['doppelt']}&fehler={e['fehler']}"
                                    f"&fremd={len(e['unbekannt'])}", status_code=303)
        return RedirectResponse(f"/bank/tan/{s.vorgang}", status_code=303)

    @app.get("/bank")
    def bank(request: Request, neu: int = -1, doppelt: int = 0, fehler: int = 0, fremd: int = 0):
        meldung = ""
        if neu >= 0:
            meldung = f"Abruf fertig: {neu} neu, {doppelt} schon vorhanden, {fehler} nicht lesbar."
            if fremd:
                meldung += (f" {fremd} weitere(s) Konto/Konten desselben Zugangs ist/sind im Cockpit nicht als "
                            "FinTS-Konto eingetragen und wurde(n) nicht abgerufen.")
        return _bank(request, meldung=meldung)

    @app.post("/bank/{name}/abrufen")
    def abrufen(request: Request, name: str):
        try:
            return _weiter(B.starten(lay, name))
        except B.BankFehler as e:
            return _bank(request, fehler=str(e), status_code=422)

    @app.get("/bank/tan/{vid}")
    def tan_seite(request: Request, vid: str):
        v = B.offen(vid)
        if v is None:
            return _bank(request, fehler="Der Abruf ist abgelaufen oder unbekannt. Bitte neu starten.",
                         status_code=404)
        return page(request, "bank_tan.html", vid=vid, a=v.anfrage, zugang=_anzeige(v.zugang), error="")

    @app.post("/bank/tan/{vid}")
    async def tan_senden(request: Request, vid: str):
        f = await form_of(request)
        v = B.offen(vid)
        if v is None:
            raise HTTPException(404)
        tan = None if v.anfrage.decoupled else f.get("tan", "")
        try:
            return _weiter(B.weiter(lay, vid, tan))
        except B.BankFehler as e:
            if B.offen(vid) is not None:             # a typing error: the request is still waiting
                return page(request, "bank_tan.html", status_code=422, vid=vid, a=v.anfrage,
                            zugang=_anzeige(v.zugang), error=str(e))
            return _bank(request, fehler=str(e), status_code=422)

    @app.post("/bank/tan/{vid}/abbrechen")
    def tan_abbrechen(vid: str):
        B.abbrechen(vid)
        return RedirectResponse("/bank", status_code=303)
