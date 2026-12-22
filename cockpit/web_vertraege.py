"""Pages for leases (milestone 2): list, detail with dated terms, manual entry, and taking a lease over from
lease-desk with quote and page for every value."""
from __future__ import annotations

from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import db as DB
from . import leasedesk as LD
from . import paths
from . import stammdaten as S
from . import vertraege as V


def ld_shas() -> dict | None:
    """{doc_id: sha256} of the lease-desk database, or None when it is not configured or not readable."""
    if LD.db_path() is None:
        return None
    try:
        con = LD.connect()
    except LD.LeaseDeskError:
        return None
    try:
        return {r[0]: r[1] for r in con.execute("SELECT doc_id, sha256 FROM documents")}
    finally:
        con.close()


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    async def form_multi(request: Request) -> tuple[dict, dict]:
        form = await request.form()
        single = {k: v for k, v in form.items() if isinstance(v, str)}
        multi = {k: [v for v in form.getlist(k) if isinstance(v, str)] for k in form.keys()}
        return single, multi

    def opts(con) -> dict:
        return {
            "parteien": [(p["id"], p["name"]) for p in S.rows(con, S.ENTITIES["partei"])],
            "rechtstraeger": [(r["id"], f"{r['kuerzel']} · {r['name']}")
                              for r in S.rows(con, S.ENTITIES["rechtstraeger"])],
            "konten": [(k["id"], f"{k['bezeichnung']} ({dict(S.ZUGRIFF)[k['zugriff']]})")
                       for k in S.rows(con, S.ENTITIES["konto"])],
            "einheiten": [(e["id"], f"{e['objekt_kuerzel']} / {e['kuerzel']} · {e['bezeichnung']}") for e in
                          con.execute("SELECT e.*, o.kuerzel AS objekt_kuerzel FROM einheit e JOIN objekt o "
                                      "ON o.id=e.objekt_id WHERE e.archiviert_am IS NULL ORDER BY o.kuerzel, e.kuerzel")],
        }

    common = {"euro": V.euro, "euro_input": V.euro_input, "art_choices": V.ART, "anpassung_choices": V.ANPASSUNG,
              "status_choices": S.STATUS, "ja_nein": S.JA_NEIN}

    @app.get("/vertraege")
    def vertraege(request: Request):
        with DB.session(lay) as con:
            rows = V.liste(con)
        return page(request, "vertraege.html", rows=rows, ld_configured=LD.db_path() is not None, **common)

    # ── manual entry ──────────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/vertraege/neu")
    def neu(request: Request):
        with DB.session(lay) as con:
            o = opts(con)
        return page(request, "vertrag_neu.html", opts=o, values={"art": "unklar"}, sel=[], errors={}, **common)

    @app.post("/vertraege/neu")
    async def anlegen(request: Request):
        f, m = await form_multi(request)
        with DB.session(lay) as con:
            try:
                vid = V.create(con, f, m.get("einheiten", []), bedingung={
                    "gueltig_ab": f.get("beginn", ""), "nettomiete": f.get("nettomiete", ""),
                    "nebenkosten": f.get("nebenkosten", ""), "ust": f.get("ust", ""),
                    "faellig_tag": f.get("faellig_tag", ""), "anpassung": f.get("anpassung", ""),
                    "status": f.get("status", ""), "quelle": "Eingabe"})
            except S.Invalid as e:
                return page(request, "vertrag_neu.html", status_code=422, opts=opts(con), values=f,
                            sel=[int(x) for x in m.get("einheiten", []) if x.isdigit()], errors=e.errors, **common)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    # ── lease-desk ────────────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/vertraege/lease-desk")
    def ld_liste(request: Request):
        try:
            con = LD.connect()
        except LD.LeaseDeskError as e:
            return page(request, "ld_liste.html", status_code=503, error=str(e), docs=[], done={})
        try:
            docs = LD.documents(con)
        finally:
            con.close()
        with DB.session(lay) as c:
            done = {d.doc_id: V.bereits_uebernommen(c, d.doc_id) for d in docs}
        return page(request, "ld_liste.html", error=None, docs=docs, done=done)

    def _import_ctx(con, doc: LD.Document, values: dict | None = None, sel=None, errors=None) -> dict:
        props = LD.vorschlaege(doc)
        by = {p.feld: p for p in props}
        if values is None:
            values = {"kuerzel": doc.doc_id, "status": "unklar", "art": "schriftlich"}
            for feld in ("beginn", "ende", "ust", "anpassung"):
                if by[feld].usable:
                    values[feld] = by[feld].wert
            for feld, key in (("nettomiete_cent", "nettomiete"), ("nebenkosten_cent", "nebenkosten")):
                if by[feld].usable:
                    values[key] = V.euro_input(by[feld].wert)
            mid = V.match_partei(con, by["mieter"].wert) if by["mieter"].usable else None
            if mid:
                values["mieter_id"] = str(mid)
            elif by["mieter"].usable:
                values["mieter_neu"] = by["mieter"].wert
            rid = V.match_rechtstraeger(con, by["vermieter"].wert) if by["vermieter"].usable else None
            if rid:
                values["vermieter_id"] = str(rid)
        stufen = LD.stufen(doc)
        return {"doc": doc, "props": props, "by": by, "values": values, "sel": sel or [], "errors": errors or {},
                "stufen": stufen, "stufen_sel": [str(i) for i, s in enumerate(stufen) if s.usable]
                if values.get("_stufen") is None else values["_stufen"],
                "other": LD.other_changes(doc), "opts": opts(con), **common}

    def _load(doc_id: str) -> LD.Document:
        try:
            con = LD.connect()
        except LD.LeaseDeskError as e:
            raise HTTPException(503, str(e))
        try:
            doc = LD.document(con, doc_id)
        finally:
            con.close()
        if doc is None:
            raise HTTPException(404)
        return doc

    @app.get("/vertraege/lease-desk/{doc_id}")
    def ld_import(request: Request, doc_id: str):
        doc = _load(doc_id)
        with DB.session(lay) as con:
            done = V.bereits_uebernommen(con, doc_id)
            if done:
                return RedirectResponse(f"/vertraege/{done['id']}", status_code=303)
            return page(request, "ld_import.html", **_import_ctx(con, doc))

    @app.post("/vertraege/lease-desk/{doc_id}")
    async def ld_import_post(request: Request, doc_id: str):
        doc = _load(doc_id)
        f, m = await form_multi(request)
        with DB.session(lay) as con:
            try:
                vid = V.import_lease(con, doc, f, m.get("einheiten", []), m.get("stufen", []))
            except S.Invalid as e:
                ctx = _import_ctx(con, doc, values={**f, "_stufen": m.get("stufen", [])},
                                  sel=[int(x) for x in m.get("einheiten", []) if x.isdigit()], errors=e.errors)
                return page(request, "ld_import.html", status_code=422, **ctx)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    # ── one lease ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _detail(request, con, vid, errors=None, bed_errors=None, values=None, status_code=200):
        v = V.get(con, vid)
        if v is None:
            raise HTTPException(404)
        ein = V.einheiten_von(con, vid)
        return page(request, "vertrag.html", status_code=status_code, v=v, values=values or v, errors=errors or {},
                    bed_errors=bed_errors or {}, einheiten=ein, sel=[e["id"] for e in ein],
                    bedingungen=V.bedingungen(con, vid), aktuell=V.bedingung_am(con, vid), belege=V.belege(con, vid),
                    opts=opts(con), **common)

    @app.get("/vertraege/{vid}")
    def detail(request: Request, vid: int):
        with DB.session(lay) as con:
            return _detail(request, con, vid)

    @app.post("/vertraege/{vid}")
    async def speichern(request: Request, vid: int):
        f, _ = await form_multi(request)
        with DB.session(lay) as con:
            try:
                V.update(con, vid, f)
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                return _detail(request, con, vid, errors=e.errors, values=f, status_code=422)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    @app.post("/vertraege/{vid}/einheiten")
    async def einheiten(request: Request, vid: int):
        _, m = await form_multi(request)
        with DB.session(lay) as con:
            try:
                V.set_einheiten(con, vid, m.get("einheiten", []))
            except S.Invalid as e:
                return _detail(request, con, vid, errors=e.errors, status_code=422)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    @app.post("/vertraege/{vid}/bedingung")
    async def bedingung(request: Request, vid: int):
        f, _ = await form_multi(request)
        with DB.session(lay) as con:
            try:
                V.add_bedingung(con, vid, {**f, "quelle": f.get("quelle") or "Eingabe"})
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                return _detail(request, con, vid, bed_errors=e.errors, status_code=422)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    @app.post("/vertraege/{vid}/bedingung/{bid}/storno")
    async def storno(request: Request, vid: int, bid: int):
        f, _ = await form_multi(request)
        with DB.session(lay) as con:
            try:
                V.storno_bedingung(con, bid, f.get("grund", ""))
            except S.Invalid as e:
                return _detail(request, con, vid, bed_errors=e.errors, status_code=422)
        return RedirectResponse(f"/vertraege/{vid}", status_code=303)

    @app.post("/vertraege/{vid}/archivieren")
    def archivieren(request: Request, vid: int):
        with DB.session(lay) as con:
            V.archive(con, vid)
        return RedirectResponse("/vertraege", status_code=303)
