"""Pages for rent control (milestone 4): monthly overview, proposals to confirm, open bank lines, CSV import with a
column mapping per account, and the yes/no question for accounts without an import."""
from __future__ import annotations

from datetime import date
from typing import Callable

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse

from . import csvimport as C
from . import db as DB
from . import mieten as M
from . import paths
from . import stammdaten as S
from . import vertraege as V

STATUS_TEXT = {"bezahlt": "bezahlt", "teilweise": "teilweise", "offen": "offen", "ueberzahlt": "überzahlt",
               "nicht_faellig": "noch nicht fällig", "soll_unklar": "Soll unklar", "abfrage": "bitte bestätigen",
               "eingegangen": "eingegangen (bestätigt)", "nicht_eingegangen": "nicht eingegangen",
               "ausserhalb": ""}


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    common = {"euro": V.euro, "status_text": STATUS_TEXT, "short_iban": S.short_iban}

    def _mieten(request, con, anzahl=6, meldung="", errors=None, status_code=200):
        bis = date.today().strftime("%Y-%m")
        props, warum = M.vorschlaege(con)
        offen = M.offene_umsaetze(con)
        prop_ids = {p.umsatz["id"] for p in props}
        return page(request, "mieten.html", status_code=status_code, rows=M.uebersicht(con, bis, anzahl),
                    monate=M.monate(bis, anzahl), props=props, offen=[u for u in offen if u["id"] not in prop_ids],
                    warum=warum, abgelegt=M.keine_miete(con), meldung=meldung, errors=errors or {}, anzahl=anzahl, **common)

    @app.get("/mieten")
    def mieten(request: Request, monate: int = 6, bestaetigt: int = -1, neu: int = -1, doppelt: int = 0,
               fehler: int = 0):
        meldung = f"{bestaetigt} Zuordnung(en) bestätigt." if bestaetigt >= 0 else ""
        if neu >= 0:
            meldung = f"Import: {neu} neu, {doppelt} schon vorhanden, {fehler} Zeile(n) nicht lesbar."
        with DB.session(lay) as con:
            return _mieten(request, con, max(3, min(monate, 24)), meldung=meldung)

    @app.post("/mieten/vorschlag")
    async def vorschlag(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                M.zuordnen(con, int(f.get("umsatz_id", 0)), int(f.get("vertrag_id", 0)), f.get("monat", ""),
                           int(f.get("betrag_cent", 0)), quelle="regel")
            except (S.Invalid, ValueError) as e:
                return _mieten(request, con, errors=getattr(e, "errors", {"betrag": str(e)}), status_code=422)
        return RedirectResponse("/mieten", status_code=303)

    @app.post("/mieten/vorschlaege-alle")
    def vorschlaege_alle(request: Request):
        with DB.session(lay) as con:
            props, _ = M.vorschlaege(con)
            for p in props:
                M.zuordnen(con, p.umsatz["id"], p.vertrag["id"], p.monat, p.betrag_cent, quelle="regel")
        return RedirectResponse(f"/mieten?bestaetigt={len(props)}", status_code=303)

    @app.post("/mieten/abfrage")
    async def abfrage(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                M.abfrage(con, int(f.get("vertrag_id", 0)), f.get("monat", ""), f.get("status", ""),
                          f.get("betrag", ""), f.get("notiz", ""))
            except (S.Invalid, ValueError) as e:
                return _mieten(request, con, errors=getattr(e, "errors", {"status": str(e)}), status_code=422)
        return RedirectResponse("/mieten", status_code=303)

    # ── one bank line ─────────────────────────────────────────────────────────────────────────────────────────────
    def _umsatz(request, con, uid, errors=None, status_code=200):
        u = con.execute("SELECT u.*, k.bezeichnung AS konto FROM umsatz u JOIN konto k ON k.id=u.konto_id "
                        "WHERE u.id=?", (uid,)).fetchone()
        if u is None:
            raise HTTPException(404)
        zs = [dict(r) for r in con.execute("SELECT z.*, v.kuerzel FROM zuordnung z JOIN vertrag v ON v.id=z.vertrag_id "
                                           "WHERE z.umsatz_id=? ORDER BY z.id", (uid,))]
        rest = u["betrag_cent"] - M.zugeordnet(con, uid)
        leases = [(v["id"], f"{v['kuerzel']} · {v['mieter'] or 'Mieter unklar'}") for v in V.liste(con)]
        return page(request, "umsatz.html", status_code=status_code, u=dict(u), zs=zs, rest=rest, leases=leases,
                    monat=u["buchungstag"][:7], errors=errors or {}, **common)

    @app.get("/mieten/umsatz/{uid}")
    def umsatz(request: Request, uid: int):
        with DB.session(lay) as con:
            return _umsatz(request, con, uid)

    @app.post("/mieten/umsatz/{uid}/zuordnen")
    async def zuordnen(request: Request, uid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                M.zuordnen(con, uid, int(f.get("vertrag_id") or 0), f.get("monat", ""), f.get("betrag", ""))
            except (S.Invalid, ValueError) as e:
                return _umsatz(request, con, uid, errors=getattr(e, "errors", {"vertrag_id": "bitte wählen"}),
                               status_code=422)
        return RedirectResponse(f"/mieten/umsatz/{uid}", status_code=303)

    @app.post("/mieten/umsatz/{uid}/ignorieren")
    async def ignorieren(request: Request, uid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                M.ignorieren(con, uid, f.get("grund", ""))
            except S.Invalid as e:
                return _umsatz(request, con, uid, errors=e.errors, status_code=422)
        return RedirectResponse("/mieten", status_code=303)

    @app.post("/mieten/umsatz/{uid}/ignorieren-zurueck")
    async def ignorieren_zurueck(request: Request, uid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                M.ignorieren_zuruecknehmen(con, uid, f.get("grund", ""))
            except S.Invalid as e:
                return _umsatz(request, con, uid, errors=e.errors, status_code=422)
        return RedirectResponse(f"/mieten/umsatz/{uid}", status_code=303)

    @app.post("/mieten/zuordnung/{zid}/storno")
    async def storno(request: Request, zid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            r = con.execute("SELECT umsatz_id FROM zuordnung WHERE id=?", (zid,)).fetchone()
            if r is None:
                raise HTTPException(404)
            try:
                M.storno(con, zid, f.get("grund", ""))
            except S.Invalid as e:
                return _umsatz(request, con, r[0], errors=e.errors, status_code=422)
        return RedirectResponse(f"/mieten/umsatz/{r[0]}", status_code=303)

    # ── CSV import ────────────────────────────────────────────────────────────────────────────────────────────────
    def _konten(con):
        return [(k["id"], k["bezeichnung"]) for k in S.rows(con, S.ENTITIES["konto"])]

    @app.get("/mieten/import")
    def import_form(request: Request):
        with DB.session(lay) as con:
            return page(request, "import_upload.html", konten=_konten(con), error="")

    def _rows(data: bytes):
        text, enc = C.decode(data)
        delim = C.sniff(text)
        return C.rows_of(text, delim), delim, enc

    def _mapping(request, con, token, konto_id, rows, delim, enc, values=None, errors=None, status_code=200):
        kz = int((values or {}).get("kopfzeile", C.guess_header(rows)))
        header = rows[kz] if kz < len(rows) else []
        return page(request, "import_mapping.html", status_code=status_code, token=token, konto_id=konto_id,
                    rows=rows[:25], kopfzeile=kz, header=header, felder=C.FELDER, formate=C.DATUMSFORMATE,
                    values=values or {"dezimal": C.decimal_guess(rows, kz), "datumsformat": "dmy"},
                    errors=errors or {}, delim={";": "Semikolon", ",": "Komma", "\t": "Tabulator"}[delim], enc=enc)

    def _vorschau(request, con, token, konto_id, rows, p, status_code=200):
        erg = C.parse(rows, p)
        return page(request, "import_vorschau.html", status_code=status_code, token=token, konto_id=konto_id,
                    erg=erg, zeilen=erg.zeilen[:200], **common)

    @app.post("/mieten/import")
    async def import_upload(request: Request, konto_id: int = Form(0), datei: UploadFile = File(None)):
        with DB.session(lay) as con:
            if not konto_id or S.get(con, S.ENTITIES["konto"], konto_id) is None:
                return page(request, "import_upload.html", status_code=422, konten=_konten(con),
                            error="Bitte ein Konto wählen.")
            data = await datei.read(C.MAX_BYTES + 1) if datei is not None else b""
            try:
                token = C.ablegen(lay, data)
                rows, delim, enc = _rows(data)
            except C.CsvFehler as e:
                return page(request, "import_upload.html", status_code=422, konten=_konten(con), error=str(e))
            (lay.tmp / f"import-{token}.name").write_text((datei.filename or "")[:120], encoding="utf-8")
            p = C.profil_of(con, konto_id)
            if p is not None and p.kopfzeile < len(rows) and C.kopf(rows[p.kopfzeile]) == p.kopf:
                p.trennzeichen, p.kodierung = delim, enc
                return _vorschau(request, con, token, konto_id, rows, p)
            return _mapping(request, con, token, konto_id, rows, delim, enc)

    @app.post("/mieten/import/{token}/spalten")
    async def import_spalten(request: Request, token: str):
        f = await form_of(request)
        konto_id = int(f.get("konto_id") or 0)
        with DB.session(lay) as con:
            try:
                rows, delim, enc = _rows(C.lesen(lay, token))
            except C.CsvFehler as e:
                return page(request, "import_upload.html", status_code=422, konten=_konten(con), error=str(e))
            if f.get("nur_kopfzeile"):
                return _mapping(request, con, token, konto_id, rows, delim, enc, values=f)
            try:
                p = C.profil_from_form(f, rows, delim, enc)
            except S.Invalid as e:
                return _mapping(request, con, token, konto_id, rows, delim, enc, values=f, errors=e.errors,
                                status_code=422)
            C.save_profil(con, konto_id, p)
            return _vorschau(request, con, token, konto_id, rows, p)

    @app.post("/mieten/import/{token}/bestaetigen")
    async def import_bestaetigen(request: Request, token: str):
        f = await form_of(request)
        konto_id = int(f.get("konto_id") or 0)
        with DB.session(lay) as con:
            try:
                data = C.lesen(lay, token)
            except C.CsvFehler as e:
                return page(request, "import_upload.html", status_code=422, konten=_konten(con), error=str(e))
            p = C.profil_of(con, konto_id)
            if p is None:
                raise HTTPException(409, "no column mapping for this account")
            rows, _, _ = _rows(data)
            name_file = lay.tmp / f"import-{token}.name"
            name = name_file.read_text(encoding="utf-8") if name_file.exists() else ""
            rep = C.importieren(con, konto_id, C.parse(rows, p), name, C.sha256(data))
            C.loeschen(lay, token)
            name_file.unlink(missing_ok=True)
        return RedirectResponse(f"/mieten?neu={rep['neu']}&doppelt={rep['doppelt']}&fehler={rep['fehler']}",
                                status_code=303)
