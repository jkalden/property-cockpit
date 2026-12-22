"""Pages for the overview, the property report, values and measures, people side by side and "Frag Claude"
(milestone 11)."""
from __future__ import annotations

from datetime import date
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import buecher as B
from . import db as DB
from . import frage as F
from . import ki, paths
from . import objektwerte as W
from . import stammdaten as S
from . import ueberblick as U
from . import vertraege as V


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:
    common = {"euro": V.euro, "fmt": S.fmt_pct, "methoden": dict(W.METHODEN), "arten": dict(W.ARTEN),
              "status_text": dict(W.STATUS)}

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    @app.get("/ueberblick")
    def ueberblick(request: Request):
        heute = date.today()
        with DB.session(lay) as con:
            zahlen = U.objekte(con, heute)
            reihe = U.verlauf(con, heute.strftime("%Y-%m"), 12)
        return page(request, "ueberblick.html", zahlen=zahlen, reihe=reihe, chart=U.balken(reihe),
                    laufzeiten=U.laufzeiten(zahlen), **common)

    def _objekt_seite(request, con, oid: int, errors=None, werte=None, status_code=200):
        heute = date.today()
        z = next((x for x in U.objekte(con, heute) if x.objekt["id"] == oid), None)
        if z is None:
            raise HTTPException(404)
        reihe = U.verlauf(con, heute.strftime("%Y-%m"), 12, objekt_id=oid)
        anteile = S.anteile(con, heute.isoformat()).get(oid, [])
        return page(request, "objektbericht.html", status_code=status_code, z=z, reihe=reihe, chart=U.balken(reihe),
                    anteile=anteile, wertansaetze=W.wertansaetze(con, oid), massnahmen=W.liste(con, oid),
                    ih_laufend=U.instandhaltung(con, oid, heute.year, z.flaeche_m2), errors=errors or {},
                    werte=werte or {}, **common)

    @app.get("/ueberblick/objekt/{oid}")
    def objekt(request: Request, oid: int):
        with DB.session(lay) as con:
            return _objekt_seite(request, con, oid)

    @app.post("/ueberblick/objekt/{oid}/wertansatz")
    async def wertansatz_neu(request: Request, oid: int):
        f = await form_of(request)
        f["objekt_id"] = str(oid)
        with DB.session(lay) as con:
            try:
                W.wertansatz_neu(con, f)
            except S.Invalid as e:
                return _objekt_seite(request, con, oid, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/ueberblick/objekt/{oid}#werte", status_code=303)

    @app.post("/ueberblick/wertansatz/{wid}/storno")
    async def wertansatz_storno(request: Request, wid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            r = con.execute("SELECT objekt_id FROM wertansatz WHERE id=?", (wid,)).fetchone()
            if r is None:
                raise HTTPException(404)
            try:
                W.wertansatz_stornieren(con, wid, f.get("grund", ""))
            except S.Invalid as e:
                return _objekt_seite(request, con, r[0], errors={"storno": "; ".join(e.errors.values())},
                                     status_code=422)
        return RedirectResponse(f"/ueberblick/objekt/{r[0]}#werte", status_code=303)

    @app.get("/ueberblick/personen")
    def personen(request: Request, jahr: int = 0):
        jahr = jahr or date.today().year - 1
        with DB.session(lay) as con:
            leute = U.personen(con, jahr)
        return page(request, "personen.html", jahr=jahr, leute=leute, **common)

    # ── measures ──────────────────────────────────────────────────────────────────────────────────────────────────

    def _objekte(con):
        return [(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["objekt"])]

    def _einheiten(con):
        return [(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["einheit"])]

    def _liste_seite(request, con, alle: bool, errors=None, werte=None, status_code=200):
        B.ableiten(con)
        return page(request, "massnahmen.html", status_code=status_code, rows=W.liste(con, auch_abgeschlossen=alle),
                    alle=alle, objekte=_objekte(con), einheiten=_einheiten(con), status=W.STATUS, arten_l=W.ARTEN,
                    errors=errors or {}, werte=werte or {}, **common)

    @app.get("/massnahmen")
    def massnahmen(request: Request, alle: int = 0):
        with DB.session(lay) as con:
            return _liste_seite(request, con, bool(alle), werte={"objekt_id": request.query_params.get("objekt", "")})

    @app.post("/massnahmen")
    async def massnahme_neu(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                mid = W.massnahme_neu(con, f)
            except S.Invalid as e:
                return _liste_seite(request, con, False, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/massnahmen/{mid}", status_code=303)

    def _massnahme_seite(request, con, mid: int, errors=None, werte=None, status_code=200):
        m = W.get(con, mid)
        if m is None:
            raise HTTPException(404)
        B.ableiten(con)
        if werte is None:
            werte = {k: ("" if m[k] is None else str(m[k])) for k in
                     ("objekt_id", "einheit_id", "titel", "art", "status", "geplant_fuer", "kosten_plan_quelle",
                      "erledigt_am", "notiz")}
            werte["kosten_plan"] = V.euro_input(m["kosten_plan_cent"])
        return page(request, "massnahme.html", status_code=status_code, m=m, belege=W.belege_der_massnahme(con, mid),
                    ist=W.ist_kosten(con, mid), kandidaten=W.beleg_kandidaten(con, mid), objekte=_objekte(con),
                    einheiten=_einheiten(con), status=W.STATUS, arten_l=W.ARTEN, errors=errors or {}, werte=werte,
                    **common)

    @app.get("/massnahmen/{mid}")
    def massnahme(request: Request, mid: int):
        with DB.session(lay) as con:
            return _massnahme_seite(request, con, mid)

    @app.post("/massnahmen/{mid}")
    async def massnahme_aendern(request: Request, mid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            if W.get(con, mid) is None:
                raise HTTPException(404)
            try:
                W.massnahme_aendern(con, mid, f)
            except S.Invalid as e:
                return _massnahme_seite(request, con, mid, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/massnahmen/{mid}", status_code=303)

    @app.post("/massnahmen/{mid}/beleg")
    async def beleg_zuordnen(request: Request, mid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            if W.get(con, mid) is None:
                raise HTTPException(404)
            try:
                bid = int(f.get("beleg_id") or 0)
                if f.get("loesen"):
                    W.beleg_loesen(con, mid, bid)
                else:
                    W.beleg_zuordnen(con, mid, bid)
            except (S.Invalid, ValueError) as e:
                msg = "; ".join(e.errors.values()) if isinstance(e, S.Invalid) else "Beleg unbekannt"
                return _massnahme_seite(request, con, mid, errors={"beleg": msg}, status_code=422)
        return RedirectResponse(f"/massnahmen/{mid}#belege", status_code=303)

    # ── Frag Claude ───────────────────────────────────────────────────────────────────────────────────────────────

    def _frage_seite(request, frage: str = "", erg=None, fehler: str = "", status_code: int = 200):
        with DB.session(lay) as con:
            an = F.verfuegbar(con)
            nutzung = ki.nutzung(con)
        return page(request, "frage.html", status_code=status_code, frage=frage, erg=erg, fehler=fehler, an=an,
                    nutzung=nutzung)

    @app.get("/frage")
    def frage_form(request: Request):
        return _frage_seite(request)

    @app.post("/frage")
    async def frage_stellen(request: Request):
        f = await form_of(request)
        text = f.get("frage", "")
        try:
            erg = F.fragen(lay, text)
        except (F.FrageFehler, ki.KiFehler) as e:
            return _frage_seite(request, text, fehler=str(e), status_code=422)
        return _frage_seite(request, text, erg=erg)
