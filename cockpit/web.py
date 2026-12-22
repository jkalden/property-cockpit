"""Pages for the master data (milestone 1): lists, forms, holdings, computed shares and the review list.

Plain HTML forms, no JavaScript. Every POST passes the Origin check in app.py and writes an audit entry
(stammdaten.py). After a successful POST the browser is redirected (303), so a reload never posts twice.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import db as DB
from . import paths
from . import stammdaten as S

LIST_COLUMNS = {
    "rechtstraeger": (("kuerzel", "Kürzel"), ("name", "Name"), ("art", "Art"), ("status", "Status")),
    "objekt": (("kuerzel", "Kürzel"), ("name", "Name"), ("ort", "Ort"), ("status", "Status")),
    "einheit": (("kuerzel", "Kürzel"), ("bezeichnung", "Bezeichnung"), ("art", "Art"), ("flaeche_m2", "m²")),
    "steuerkonto": (("rt", "Rechtsträger"), ("finanzamt", "Finanzamt"), ("steuerarten", "Steuerarten"),
                    ("status", "Status")),
    "partei": (("name", "Name"), ("art", "Art"), ("absender", "Mail-Absender")),
    "konto": (("rt", "Inhaber"), ("bezeichnung", "Bezeichnung"), ("bank", "Bank"), ("iban_kurz", "IBAN"),
              ("zugriff", "Abruf")),
    "vorgang": (("titel", "Titel"), ("status", "Status")),
}
SECTIONS = ("rechtstraeger", "objekt", "einheit", "steuerkonto", "konto", "partei", "vorgang")


def _choice_label(ent: S.Entity, name: str, value):
    for f in ent.fields:
        if f.name == name and f.kind == "choice":
            return dict(f.choices).get(value, value)
    return value


def _options(con) -> dict:
    """Choices for ref fields and holding targets."""
    rts = S.rows(con, S.ENTITIES["rechtstraeger"])
    objs = S.rows(con, S.ENTITIES["objekt"])
    return {
        "rechtstraeger": [(r["id"], f"{r['kuerzel']} · {r['name']}") for r in rts],
        "objekt": [(o["id"], f"{o['kuerzel']} · {o['name']}") for o in objs],
        "ziel": [(f"rt:{r['id']}", f"{r['kuerzel']} · {r['name']}") for r in rts if r["art"] != "person"]
                + [(f"obj:{o['id']}", f"Objekt {o['kuerzel']} · {o['name']}") for o in objs],
    }


def _decorate(con, key: str, rows: list[dict]) -> list[dict]:
    ent = S.ENTITIES[key]
    rt_names = {r["id"]: r["kuerzel"] for r in con.execute("SELECT id, kuerzel FROM rechtstraeger")}
    out = []
    for r in rows:
        d = dict(r)
        d["_title"] = S.display(ent, r)
        d["rt"] = rt_names.get(r.get("rechtstraeger_id") or r.get("inhaber_id"), "")
        d["iban_kurz"] = S.short_iban(r.get("iban"))
        for f in ent.fields:
            if f.kind == "choice":
                d[f.name] = _choice_label(ent, f.name, r.get(f.name))
        out.append(d)
    return out


def _eingang_hinweise(con) -> list[S.Hinweis]:
    out = []
    n = con.execute("SELECT count(*) FROM eingang WHERE status='offen'").fetchone()[0]
    if n:
        out.append(S.Hinweis(f"{n} Karte(n) im Eingang warten auf deine Entscheidung", "/eingang"))
    u = con.execute("SELECT count(*) FROM mail WHERE status='unbekannt'").fetchone()[0]
    if u:
        out.append(S.Hinweis(f"{u} Mail(s) von unbekannten Absendern: zulassen oder ignorieren", "/eingang"))
    f = con.execute("SELECT letzter_fehler FROM mail_sync WHERE letzter_fehler IS NOT NULL").fetchone()
    if f:
        out.append(S.Hinweis(f"Postfach: {f[0]}", "/eingang"))
    from . import bank, buecher, ustva
    out += [S.Hinweis(t, "/bank") for t in bank.hinweise(con)]
    out += buecher.fragen(con) + ustva.hinweise(con)
    return out


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    def entity(key: str) -> S.Entity:
        if key not in S.ENTITIES:
            raise HTTPException(404)
        return S.ENTITIES[key]

    async def form_of(request: Request) -> dict:
        return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}

    # ── overview ──────────────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/stammdaten")
    def stammdaten(request: Request):
        with DB.session(lay) as con:
            sections = [(S.ENTITIES[k], LIST_COLUMNS[k], _decorate(con, k, S.rows(con, S.ENTITIES[k])))
                        for k in SECTIONS]
        return page(request, "stammdaten.html", sections=sections)

    # ── holdings (before the generic routes, which would shadow them) ─────────────────────────────────────────────
    @app.get("/neu/beteiligung")
    def beteiligung_neu(request: Request, halter_id: str = "", ziel: str = ""):
        with DB.session(lay) as con:
            opts = _options(con)
        return page(request, "beteiligung_neu.html", opts=opts, values={"halter_id": halter_id, "ziel": ziel},
                    errors={}, status_choices=S.STATUS)

    @app.post("/neu/beteiligung")
    async def beteiligung_anlegen(request: Request):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                S.add_beteiligung(con, int(f.get("halter_id") or 0), f.get("ziel", ""), f.get("quote", ""),
                                  f.get("gueltig_von", ""), f.get("quelle", ""), f.get("status", S.UNKLAR))
            except S.Invalid as e:
                return page(request, "beteiligung_neu.html", status_code=422, opts=_options(con), values=f,
                            errors=e.errors, status_choices=S.STATUS)
        rt, obj = S.parse_ziel(f.get("ziel", ""))
        back = f"/e/rechtstraeger/{rt}" if rt is not None else f"/e/objekt/{obj}"
        return RedirectResponse(back, status_code=303)

    @app.get("/e/beteiligung/{rid}")
    def beteiligung_detail(request: Request, rid: int):
        with DB.session(lay) as con:
            rows = [b for b in S.beteiligungen(con) if b["id"] == rid]
            if not rows:
                raise HTTPException(404)
        return page(request, "beteiligung.html", b=rows[0], errors={}, status_choices=S.STATUS)

    @app.post("/e/beteiligung/{rid}/{action}")
    async def beteiligung_aktion(request: Request, rid: int, action: str):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                if action == "aendern":
                    S.change_beteiligung(con, rid, f.get("quote", ""), f.get("ab", ""), f.get("quelle", ""),
                                         f.get("status", S.UNKLAR))
                elif action == "beenden":
                    S.end_beteiligung(con, rid, f.get("bis", ""))
                elif action == "status":
                    S.set_beteiligung_status(con, rid, f.get("status", ""), f.get("quelle", ""))
                else:
                    raise HTTPException(404)
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                b = [x for x in S.beteiligungen(con) if x["id"] == rid][0]
                return page(request, "beteiligung.html", status_code=422, b=b, errors=e.errors,
                            status_choices=S.STATUS)
        return RedirectResponse(f"/e/beteiligung/{rid}", status_code=303)

    # ── VAT option of a unit ──────────────────────────────────────────────────────────────────────────────────────
    @app.post("/e/einheit/{rid}/ust")
    async def einheit_ust(request: Request, rid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            if S.get(con, S.ENTITIES["einheit"], rid) is None:
                raise HTTPException(404)
            try:
                S.set_ust(con, rid, f.get("option", ""), f.get("ab", ""), f.get("quelle", ""))
            except S.Invalid as e:
                return _detail(request, con, "einheit", rid, errors={}, ust_errors=e.errors, status_code=422)
        return RedirectResponse(f"/e/einheit/{rid}", status_code=303)

    # ── review list ───────────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/pruefliste")
    def pruefliste(request: Request):
        from . import fristen
        from . import vertraege as V
        from .web_fristen import ablauf_hinweise
        from .web_vertraege import ld_shas
        with DB.session(lay) as con:
            from . import mieten as M
            hints = (ablauf_hinweise(con) + _eingang_hinweise(con) + M.hinweise(con) + S.hinweise(con)
                     + fristen.hinweise(con) + V.hinweise(con, ld_shas=ld_shas()))
            punkte = S.rows(con, S.ENTITIES["pruefpunkt"])
        offen = [p for p in punkte if not p["erledigt_am"]]
        erledigt = [p for p in punkte if p["erledigt_am"]]
        return page(request, "pruefliste.html", hints=hints, offen=offen, erledigt=erledigt)

    @app.post("/e/pruefpunkt/{rid}/antwort")
    async def pruefpunkt_antwort(request: Request, rid: int):
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                S.answer(con, rid, f.get("antwort", ""))
            except S.Invalid:
                pass
        return RedirectResponse("/pruefliste", status_code=303)

    @app.post("/e/pruefpunkt/{rid}/wieder-oeffnen")
    def pruefpunkt_oeffnen(request: Request, rid: int):
        with DB.session(lay) as con:
            S.reopen(con, rid)
        return RedirectResponse("/pruefliste", status_code=303)

    # ── computed shares ───────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/anteile")
    def anteile(request: Request, stichtag: str = ""):
        try:
            tag = S.parse_date(stichtag) if stichtag else date.today().isoformat()
        except ValueError:
            tag = date.today().isoformat()
        with DB.session(lay) as con:
            objs = {o["id"]: o for o in S.rows(con, S.ENTITIES["objekt"])}
            result = [(objs[oid], lst) for oid, lst in S.anteile(con, tag).items()]
        return page(request, "anteile.html", tag=tag, result=result, fmt=S.fmt_pct)

    # ── generic entities ──────────────────────────────────────────────────────────────────────────────────────────
    @app.get("/neu/{key}")
    def neu(request: Request, key: str):
        ent = entity(key)
        values = {k: v for k, v in request.query_params.items()}
        with DB.session(lay) as con:
            opts = _options(con)
        return page(request, "neu.html", ent=ent, values=values, errors={}, opts=opts)

    @app.post("/neu/{key}")
    async def anlegen(request: Request, key: str):
        ent = entity(key)
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                rid = S.create(con, key, f)
            except S.Invalid as e:
                return page(request, "neu.html", status_code=422, ent=ent, values=f, errors=e.errors,
                            opts=_options(con))
        return RedirectResponse(f"/e/{key}/{rid}", status_code=303)

    def _detail(request, con, key, rid, errors, values=None, status_code=200, ust_errors=None):
        ent = entity(key)
        row = S.get(con, ent, rid)
        if row is None:
            raise HTTPException(404)
        ctx = {"ent": ent, "row": row, "values": values or row, "errors": errors, "opts": _options(con),
               "ust_errors": ust_errors or {}, "title": S.display(ent, row)}
        if key == "rechtstraeger":
            ctx["gesellschafter"] = S.beteiligungen(con, ziel_rt_id=rid)
            ctx["haelt"] = S.beteiligungen(con, halter_id=rid)
            ctx["steuerkonten"] = S.rows(con, S.ENTITIES["steuerkonto"], where="rechtstraeger_id=?", args=(rid,))
            ctx["konten"] = _decorate(con, "konto", S.rows(con, S.ENTITIES["konto"], where="inhaber_id=?",
                                                           args=(rid,)))
        elif key == "objekt":
            ctx["eigentuemer"] = S.beteiligungen(con, ziel_objekt_id=rid)
            ctx["einheiten"] = [dict(e, ust=S.ust_am(con, e["id"], date.today().isoformat())) for e in
                                S.rows(con, S.ENTITIES["einheit"], where="objekt_id=?", args=(rid,))]
        elif key == "einheit":
            ctx["ust"] = S.ust_history(con, rid)
            ctx["ja_nein"] = S.JA_NEIN
        return page(request, "detail.html", status_code=status_code, **ctx)

    @app.get("/e/{key}/{rid}")
    def detail(request: Request, key: str, rid: int):
        with DB.session(lay) as con:
            return _detail(request, con, key, rid, errors={})

    @app.post("/e/{key}/{rid}")
    async def speichern(request: Request, key: str, rid: int):
        entity(key)
        f = await form_of(request)
        with DB.session(lay) as con:
            try:
                S.update(con, key, rid, f)
            except KeyError:
                raise HTTPException(404)
            except S.Invalid as e:
                return _detail(request, con, key, rid, errors=e.errors, values=f, status_code=422)
        return RedirectResponse(f"/e/{key}/{rid}", status_code=303)

    @app.post("/e/{key}/{rid}/archivieren")
    def archivieren(request: Request, key: str, rid: int):
        entity(key)
        with DB.session(lay) as con:
            S.archive(con, key, rid)
        return RedirectResponse("/stammdaten", status_code=303)
