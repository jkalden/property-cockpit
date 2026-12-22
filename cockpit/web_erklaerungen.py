"""Pages for the annual worksheets (milestone 10): the owner's answers, category assignment, worksheets."""
from __future__ import annotations

from datetime import date
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

from . import db as DB
from . import erklaerungen as E
from . import paths
from . import stammdaten as S
from . import vertraege as V


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    def _rts(con):
        return [(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["rechtstraeger"])]

    def _objekte(con):
        return [(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["objekt"])]

    def _angaben_seite(request, con, jahr: int, errors=None, werte=None, status_code=200):
        rows = [dict(r) for r in con.execute(
            "SELECT a.*, r.kuerzel AS rt, o.kuerzel AS objekt FROM steuer_angabe a JOIN rechtstraeger r ON "
            "r.id=a.rechtstraeger_id LEFT JOIN objekt o ON o.id=a.objekt_id WHERE a.jahr=? ORDER BY a.id DESC",
            (jahr,))]
        return page(request, "erklaerungen_angaben.html", status_code=status_code, jahr=jahr, rows=rows,
                    rts=_rts(con), objekte=_objekte(con), arten={**E.ANGABEN, **E.PERSON_BETRAEGE},
                    errors=errors or {}, werte=werte or {},
                    euro=V.euro)

    @app.get("/erklaerungen/angaben")
    def angaben(request: Request, jahr: int = 0):
        with DB.session(lay) as con:
            return _angaben_seite(request, con, jahr or date.today().year - 1)

    @app.post("/erklaerungen/angaben")
    async def angabe_neu(request: Request):
        f = await form_of(request)
        jahr = int(f["jahr"]) if (f.get("jahr") or "").isdigit() else date.today().year - 1
        with DB.session(lay) as con:
            try:
                rt = int(f.get("rechtstraeger_id") or 0)
                if not rt:
                    raise S.Invalid({"rechtstraeger_id": "bitte wählen"})
                obj = int(f["objekt_id"]) if (f.get("objekt_id") or "").isdigit() else None
                if f.get("schluessel") == "afa" and obj is None:
                    raise S.Invalid({"objekt_id": "AfA gehört zu einem Objekt"})
                E.angabe_setzen(con, rt, obj if f.get("schluessel") == "afa" else None, jahr, f.get("schluessel", ""),
                                f.get("betrag", ""), f.get("begruendung", ""))
            except S.Invalid as e:
                return _angaben_seite(request, con, jahr, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse(f"/erklaerungen/angaben?jahr={jahr}", status_code=303)

    def _kategorien_seite(request, con, errors=None, status_code=200):
        genutzt = [r[0] for r in con.execute("SELECT DISTINCT kategorie FROM beleg WHERE storniert_am IS NULL AND "
                                             "kategorie IS NOT NULL AND kategorie<>'' ORDER BY kategorie")]
        zugeordnet = {r["kategorie"].lower(): dict(r) for r in con.execute("SELECT * FROM kategorie_zeile")}
        return page(request, "erklaerungen_kategorien.html", status_code=status_code, genutzt=genutzt,
                    zugeordnet=zugeordnet, posten=E.WERBUNGSKOSTEN, errors=errors or {})

    @app.get("/erklaerungen")
    def uebersicht(request: Request, jahr: int = 0):
        jahr = jahr or date.today().year - 1
        with DB.session(lay) as con:
            zeilen = []
            for r in S.rows(con, S.ENTITIES["rechtstraeger"]):
                blaetter = []
                for sk in con.execute("SELECT * FROM steuerkonto WHERE rechtstraeger_id=? AND archiviert_am IS NULL "
                                      "AND ust_zeitraum IN ('monat','quartal','jahr')", (r["id"],)):
                    blaetter.append({"titel": "USt-Jahreserklärung", "link": f"/erklaerungen/ust/{sk['id']}/{jahr}",
                                     "fall": E.aktuelles(con, "ust_jahr", r["id"], None, jahr)})
                if r["art"] in ("person", "gbr", "gemeinschaft"):
                    for oid in E.objekte_des_jahres(con, r["id"], jahr):
                        o = con.execute("SELECT kuerzel FROM objekt WHERE id=?", (oid,)).fetchone()
                        form = "anlage_v" if r["art"] == "person" else "fe_v_objekt"
                        blaetter.append({"titel": f"{E.formular(form)['titel']} {o[0]}",
                                         "link": f"/erklaerungen/v/{r['id']}/{oid}/{jahr}",
                                         "fall": E.aktuelles(con, form, r["id"], oid, jahr)})
                zeilen.append({"rt": r, "blaetter": blaetter})
            return page(request, "erklaerungen.html", jahr=jahr, zeilen=zeilen)

    def _blatt_seite(request, con, blatt, basis: str, fehler: str = "", status_code: int = 200):
        oid = blatt.objekt["id"] if blatt.objekt else None
        fall = E.aktuelles(con, blatt.form, blatt.rechtstraeger["id"], oid, blatt.jahr)
        geaendert = bool(fall) and blatt.fertig and fall["werte_hash"] != blatt.hash()
        return page(request, "erklaerungen_blatt.html", status_code=status_code, b=blatt, fall=fall,
                    geaendert=geaendert, basis=basis, fehler=fehler, euro=V.euro, heute=date.today().isoformat())

    def _blatt(con, art: str, a: int, b: int, jahr: int):
        if art == "ust":
            return E.ust_jahr(con, a, jahr), f"/erklaerungen/ust/{a}/{jahr}"
        return E.anlage_v(con, a, b, jahr), f"/erklaerungen/v/{a}/{b}/{jahr}"

    @app.get("/erklaerungen/ust/{skid}/{jahr}")
    def blatt_ust(request: Request, skid: int, jahr: int):
        with DB.session(lay) as con:
            blatt, basis = _blatt(con, "ust", skid, 0, jahr)
            return _blatt_seite(request, con, blatt, basis)

    @app.get("/erklaerungen/v/{rt}/{oid}/{jahr}")
    def blatt_v(request: Request, rt: int, oid: int, jahr: int):
        with DB.session(lay) as con:
            blatt, basis = _blatt(con, "v", rt, oid, jahr)
            return _blatt_seite(request, con, blatt, basis)

    async def _aktion(request: Request, art: str, a: int, b: int, jahr: int, was: str):
        f = await form_of(request)
        with DB.session(lay) as con:
            blatt, basis = _blatt(con, art, a, b, jahr)
            try:
                if was == "bestaetigen":
                    E.bestaetigen(con, blatt)
                else:
                    fall = E.aktuelles(con, blatt.form, blatt.rechtstraeger["id"],
                                       blatt.objekt["id"] if blatt.objekt else None, jahr)
                    if fall is None:
                        raise S.Invalid({"am": "erst bestätigen"})
                    E.als_uebermittelt(con, fall["id"], f.get("am", ""))
            except S.Invalid as e:
                return _blatt_seite(request, con, blatt, basis, fehler="; ".join(e.errors.values()), status_code=422)
        return RedirectResponse(basis, status_code=303)

    @app.post("/erklaerungen/ust/{skid}/{jahr}/{was}")
    async def aktion_ust(request: Request, skid: int, jahr: int, was: str):
        return await _aktion(request, "ust", skid, 0, jahr, was)

    @app.post("/erklaerungen/v/{rt}/{oid}/{jahr}/{was}")
    async def aktion_v(request: Request, rt: int, oid: int, jahr: int, was: str):
        return await _aktion(request, "v", rt, oid, jahr, was)

    def _person_seite(request, con, rt: int, jahr: int, fehler: str = "", meldung: str = "", status_code: int = 200):
        from . import mailledger as ML
        r = con.execute("SELECT * FROM rechtstraeger WHERE id=?", (rt,)).fetchone()
        if r is None:
            from fastapi import HTTPException
            raise HTTPException(404)
        einkuenfte, offen = E.person_uebersicht(con, rt, jahr)
        return page(request, "erklaerungen_person.html", status_code=status_code, rt=dict(r), jahr=jahr,
                    einkuenfte=einkuenfte, offen=offen, ml=ML.summen(con, rt, jahr),
                    art=E.angabe(con, rt, None, jahr, "einkunftsart_handel"), fehler=fehler, meldung=meldung,
                    euro=V.euro)

    @app.get("/erklaerungen/person/{rt}/{jahr}")
    def person(request: Request, rt: int, jahr: int, neu: int = -1):
        with DB.session(lay) as con:
            return _person_seite(request, con, rt, jahr,
                                 meldung=f"{neu} Zeilen aus mail-to-ledger eingelesen." if neu >= 0 else "")

    @app.post("/erklaerungen/person/{rt}/{jahr}/mail-to-ledger")
    async def ml_upload(request: Request, rt: int, jahr: int):
        from . import mailledger as ML
        form = await request.form()
        try:                                              # read the bytes, then close the temporary file
            datei = form.get("datei")
            data = await datei.read(ML.MAX_BYTES + 1) if datei is not None and hasattr(datei, "read") else b""
        finally:
            await form.close()
        with DB.session(lay) as con:
            try:
                res = ML.importieren(con, rt, jahr, data, getattr(datei, "filename", "") or "")
            except (ML.MlFehler, S.Invalid) as e:
                msg = str(e) if isinstance(e, ML.MlFehler) else "; ".join(e.errors.values())
                return _person_seite(request, con, rt, jahr, fehler=msg, status_code=422)
        return RedirectResponse(f"/erklaerungen/person/{rt}/{jahr}?neu={res['zeilen']}", status_code=303)

    @app.post("/erklaerungen/person/{rt}/{jahr}/einkunftsart")
    async def einkunftsart(request: Request, rt: int, jahr: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                E.angabe_text_setzen(con, rt, jahr, "einkunftsart_handel", f.get("text", ""), f.get("begruendung", ""))
            except S.Invalid as e:
                return _person_seite(request, con, rt, jahr, fehler="; ".join(e.errors.values()), status_code=422)
        return RedirectResponse(f"/erklaerungen/person/{rt}/{jahr}", status_code=303)

    @app.post("/erklaerungen/export/{rt}/{jahr}")
    def export(rt: int, jahr: int):
        from fastapi import HTTPException
        from fastapi.responses import Response

        from . import exportpaket
        with DB.session(lay) as con:
            try:
                name, data = exportpaket.bauen(con, lay, rt, jahr)
            except ValueError:
                raise HTTPException(404)
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/erklaerungen/kategorien")
    def kategorien(request: Request):
        with DB.session(lay) as con:
            return _kategorien_seite(request, con)

    @app.post("/erklaerungen/kategorien")
    async def kategorie_setzen(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                E.kategorie_zuordnen(con, f.get("kategorie", ""), f.get("posten", ""), f.get("begruendung", ""))
            except S.Invalid as e:
                return _kategorien_seite(request, con, errors=e.errors, status_code=422)
        return RedirectResponse("/erklaerungen/kategorien", status_code=303)
