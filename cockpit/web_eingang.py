"""Pages for the inbox (milestone 6): upload photos, scans and PDFs (several at once), type a note, see the cards,
accept or discard them, look at the stored document."""
from __future__ import annotations

from typing import Callable

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from . import db as DB
from . import eingang as E
from . import karten as K
from . import ki, paths
from . import mail as M
from . import stammdaten as S
from . import vertraege as V
from . import vorschlag as VS

MAX_DATEIEN = 50


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    def _opts(con) -> dict:
        return {"objekte": [(o["id"], f"{o['kuerzel']} · {o['name']}") for o in S.rows(con, S.ENTITIES["objekt"])],
                "rechtstraeger": [(r["id"], f"{r['kuerzel']} · {r['name']}")
                                  for r in S.rows(con, S.ENTITIES["rechtstraeger"])],
                "ablage": K.ABLAGE_ARTEN}

    def _eingang(request, con, meldung="", fehler="", status_code=200):
        wartend = [dict(r) for r in con.execute("SELECT id, form, dateiname, erfasst_am, fehler FROM dokument "
                                                "WHERE status='neu' ORDER BY id")]
        freigabe = con.execute("SELECT 1 FROM settings WHERE key='ki_freigabe'").fetchone() is not None
        return page(request, "eingang.html", status_code=status_code, karten=K.offene(con), wartend=wartend,
                    meldung=meldung, fehler=fehler, ki_an=freigabe, nutzung=ki.nutzung(con), euro=V.euro,
                    unbekannte=M.unbekannte(con), mailstatus=M.status(con))

    @app.post("/mail/absender")
    async def absender(request: Request):
        f = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        wahl = f.get("wahl", "")
        muster = f.get("muster", "")
        with DB.session(lay) as con:
            try:
                n = M.absender_entscheiden(con, muster, wahl)
            except M.MailFehler as e:
                return _eingang(request, con, fehler=str(e), status_code=422)
        return RedirectResponse(f"/eingang?absender={wahl}&anzahl={n}", status_code=303)

    @app.post("/mail/abrufen")
    def mail_abrufen(request: Request):
        from . import jobs
        jobs.run(lay, "mail", "knopf")
        with DB.session(lay) as con:
            lauf = con.execute("SELECT max(id) FROM job_lauf WHERE job='mail'").fetchone()[0]
        return RedirectResponse(f"/betrieb?lauf={lauf}", status_code=303)

    @app.post("/eingang/{eid}/entwurf")
    def entwurf(request: Request, eid: int):
        from decimal import Decimal
        with DB.session(lay) as con:
            llm = VS.llm_fuer(lay, con)
            if llm is None:
                return _karte(request, con, eid, errors={"entwurf": "Die KI ist nicht freigegeben."}, status_code=409)
            try:
                VS.antwort_entwerfen(con, eid, llm, ki.Budget(Decimal("0.10")))
            except KeyError:
                raise HTTPException(404)
            except ki.KiFehler as e:
                return _karte(request, con, eid, errors={"entwurf": str(e)}, status_code=422)
        return RedirectResponse(f"/eingang/{eid}#entwurf", status_code=303)

    @app.get("/eingang")
    def eingang(request: Request, n: int = -1, karten: int = -1, fehler: int = 0, usd: str = "",
                absender: str = "", anzahl: int = 0):
        meldung = ""
        if absender == "zulassen":
            meldung = f"Absender zugelassen; {anzahl} wartende Mail(s) werden beim nächsten Abruf gelesen."
        elif absender == "ignorieren":
            meldung = f"Absender ignoriert; {anzahl} Kopfzeile(n) gelöscht."
        elif n >= 0:
            meldung = f"{n} Dokument(e) aufgenommen; die Vorschläge entstehen im Hintergrund. Seite neu laden."
        elif karten >= 0:
            meldung = f"{karten} Vorschlag/Vorschläge, {fehler} Fehler, Kosten {usd} USD."
        with DB.session(lay) as con:
            return _eingang(request, con, meldung=meldung)

    @app.post("/eingang/hochladen")
    async def hochladen(request: Request, background: BackgroundTasks):
        form = await request.form()
        try:                                              # read everything, then close the temporary files
            alle = [f for f in form.getlist("dateien") if hasattr(f, "read")]
            dateien = [(f.filename or "", await f.read(E.MAX_BYTES + 1)) for f in alle[:MAX_DATEIEN]]
            zuviel = [f.filename or "?" for f in alle[MAX_DATEIEN:]]
            notiz = form.get("notiz")
        finally:
            await form.close()
        neu, fehler = [], []
        with DB.session(lay) as con:
            for name, data in dateien:
                if not data and not name:                 # the empty field of a form without a file
                    continue
                try:
                    did, created = E.aufnehmen(con, lay, data, name)
                    if created:
                        neu.append(did)
                except E.EingangFehler as e:
                    fehler.append(f"{name}: {e}")
            if isinstance(notiz, str) and notiz.strip():
                try:
                    neu.append(E.notiz(con, notiz))
                except E.EingangFehler as e:
                    fehler.append(str(e))
            if zuviel:
                fehler.append(f"höchstens {MAX_DATEIEN} Dateien auf einmal, nicht aufgenommen: {', '.join(zuviel)}")
            if neu:                                       # also when another file of the upload failed
                background.add_task(VS.verarbeiten, lay, neu)
            if fehler:
                return _eingang(request, con, fehler="; ".join(fehler), status_code=422,
                                meldung=f"{len(neu)} Dokument(e) aufgenommen." if neu else "")
        return RedirectResponse(f"/eingang?n={len(neu)}", status_code=303)

    @app.post("/eingang/verarbeiten")
    def jetzt(request: Request):
        res = VS.verarbeiten(lay)
        return RedirectResponse(f"/eingang?karten={res['karten']}&fehler={res['fehler']}"
                                f"&usd={res['kosten_usd']:.4f}", status_code=303)

    def _karte(request, con, eid, errors=None, values=None, status_code=200):
        try:
            k = K.karte(con, eid)
        except KeyError:
            raise HTTPException(404)
        v = k["vorschlag"]
        werte = values or {
            "art": k["art"] if k["art"] != "pruefung" else (v.get("vorschlag_art") if v.get("vorschlag_art") not in
                                                          (None, "pruefung") else "aufgabe"),
            "titel": v.get("titel") or "", "absender": v.get("absender") or "", "datum": v.get("datum") or "",
            "brutto": K.euro_input(v.get("brutto_cent")), "faellig_am": v.get("faellig_am") or "",
            "uhrzeit": v.get("uhrzeit") or "", "objekt_id": "", "notiz": ""}
        if not values:
            if v.get("objekt"):
                r = con.execute("SELECT id FROM objekt WHERE kuerzel=?", (v["objekt"],)).fetchone()
                werte["objekt_id"] = str(r[0]) if r else ""
            for i, u in enumerate(v.get("ust") or []):
                werte[f"ust_satz_{i}"] = str(u["satz"])
                werte[f"ust_betrag_{i}"] = K.euro_input(u["betrag_cent"])
        return page(request, "karte.html", status_code=status_code, k=k, v=v, werte=werte, errors=errors or {},
                    opts=_opts(con), euro=V.euro)

    @app.get("/eingang/{eid}")
    def karte(request: Request, eid: int):
        with DB.session(lay) as con:
            return _karte(request, con, eid)

    @app.post("/eingang/{eid}/annehmen")
    async def annehmen(request: Request, eid: int):
        f = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        with DB.session(lay) as con:
            try:
                tbl, rid = K.annehmen(con, eid, f.get("art", ""), f)
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                return _karte(request, con, eid, errors=e.errors, values=f, status_code=422)
        return RedirectResponse("/eingang", status_code=303)

    @app.post("/eingang/{eid}/verwerfen")
    async def verwerfen(request: Request, eid: int):
        f = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        with DB.session(lay) as con:
            try:
                K.verwerfen(con, eid, f.get("grund", ""))
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                return _karte(request, con, eid, errors=e.errors, status_code=422)
        return RedirectResponse("/eingang", status_code=303)

    @app.get("/dokument/{did}/datei")
    def datei(request: Request, did: int):
        with DB.session(lay) as con:
            r = con.execute("SELECT rel_pfad, mime FROM dokument WHERE id=?", (did,)).fetchone()
        if r is None or not r["rel_pfad"]:
            raise HTTPException(404)
        p = (lay.root / r["rel_pfad"]).resolve()
        if lay.root.resolve() not in p.parents or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p, media_type=r["mime"], headers={"Content-Disposition": "inline"})

    @app.get("/belege")
    def belege(request: Request):
        with DB.session(lay) as con:
            return page(request, "belege.html", belege=K.belege(con), euro=V.euro)
