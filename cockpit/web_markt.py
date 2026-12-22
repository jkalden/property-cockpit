"""Market data pages and the signed delivery hook for the n8n check run (milestone 12)."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import db as DB
from . import jobs, paths
from . import markt as MK
from . import stammdaten as S
from . import ueberblick as U
from . import vertraege as V


def fmt_wert(v) -> str:
    """German number format without trailing zeros: 1234.5 -> "1.234,5"."""
    if v in (None, ""):
        return ""
    d = Decimal(str(v))
    s = f"{d:,f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def fmt_m2(v) -> str:
    """Rents per m²: always two decimals ("5,50")."""
    return "" if v in (None, "") else fmt_wert(Decimal(str(v)).quantize(Decimal("0.01")))


def register(app: FastAPI, lay: paths.Layout, page: Callable) -> None:

    def _vergleiche(con) -> list[dict]:
        """Own net rent per m² against every market range the owner linked to a property."""
        eigen = {z.objekt["id"]: z for z in U.objekte(con)}
        out = []
        for p in MK.liste(con):
            if p["objekt_id"] is None or p["spanne_von"] is None or p["einheit"] != "eur_m2_monat":
                continue
            z = eigen.get(p["objekt_id"])
            e = Decimal(z.netto_je_m2_cent) / 100 if z and z.netto_je_m2_cent is not None else None
            out.append({"p": p, "eigen": e, "vorbehalte": z.vorbehalte if z else [],
                        "geo": MK.spanne_geo(Decimal(p["spanne_von"]), Decimal(p["spanne_bis"]), e)})
        return out

    def _verlaeufe(con) -> list[dict]:
        out = []
        for r in MK.reihen().values():
            werte = MK.reihe_werte(con, r["quelle"], r["id"])
            if werte:
                out.append({"titel": r["titel"], "einheit": r["einheit"], "quelle": MK.quellen()[r["quelle"]],
                            "werte": werte, "geo": MK.linie(werte[-40:])})
        seen = {(r["quelle"], r["id"]) for r in MK.reihen().values()}
        for (q, reihe, titel, einheit) in con.execute(
                "SELECT quelle, reihe, max(titel), max(einheit) FROM marktpunkt WHERE storniert_am IS NULL AND "
                "wert IS NOT NULL GROUP BY quelle, reihe HAVING count(*) >= 2"):
            if (q, reihe) in seen:
                continue
            werte = MK.reihe_werte(con, q, reihe)
            out.append({"titel": titel, "einheit": einheit, "quelle": MK.quellen().get(q, {"name": q}),
                        "werte": werte, "geo": MK.linie(werte[-40:])})
        return out

    def _seite(request, con, errors=None, werte=None, status_code=200):
        return page(request, "markt.html", status_code=status_code, punkte=MK.liste(con), vergleiche=_vergleiche(con),
                    verlaeufe=_verlaeufe(con), quellen=MK.quellen(), reihen=MK.reihen(),
                    verboten=MK.katalog().get("verboten", []), einheiten=MK.EINHEITEN, abrufe=MK.abrufe(con, 10),
                    objekte=[(r["id"], r["kuerzel"]) for r in S.rows(con, S.ENTITIES["objekt"])],
                    errors=errors or {}, werte=werte or {}, euro=V.euro, fmt=fmt_wert, fmt2=fmt_m2, demo=lay.kind == "demo")

    @app.get("/markt")
    def markt(request: Request):
        with DB.session(lay) as con:
            return _seite(request, con)

    @app.post("/markt")
    async def erfassen(request: Request):
        f = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        with DB.session(lay) as con:
            try:
                MK.erfassen(con, f, demo=lay.kind == "demo")
            except S.Invalid as e:
                return _seite(request, con, errors=e.errors, werte=f, status_code=422)
        return RedirectResponse("/markt", status_code=303)

    @app.post("/markt/{pid}/storno")
    async def storno(request: Request, pid: int):
        f = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
        with DB.session(lay) as con:
            try:
                MK.stornieren(con, pid, f.get("grund", ""))
            except S.Invalid as e:
                if "marktpunkt" in e.errors:
                    raise HTTPException(404)
                return _seite(request, con, errors={"storno": "; ".join(e.errors.values())}, status_code=422)
        return RedirectResponse("/markt", status_code=303)

    # ── the signed delivery from the n8n check run ────────────────────────────────────────────────────────────────
    @app.post("/api/hooks/markt/{reihe}")
    async def lieferung(request: Request, reihe: str):
        body = await request.body()
        if len(body) > MK.MAX_BYTES * 2:
            return JSONResponse({"detail": "too large"}, status_code=413)
        try:
            text = json.loads(body)["inhalt"]
            if not isinstance(text, str):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"detail": 'expected JSON {"inhalt": "<raw answer>"}'}, status_code=400)
        ts = request.headers.get("x-cockpit-timestamp", "")
        with DB.session(lay) as con:
            try:
                jobs.check_signed(con, jobs.markt_nachricht(ts, reihe, text), ts,
                                  request.headers.get("x-cockpit-signature", ""))
            except jobs.HookRefused as e:
                return JSONResponse({"detail": e.detail}, status_code=e.status)
            try:
                res = MK.einspielen(con, reihe, text, ablage=lay.root / "markt-roh")
            except MK.MarktFehler as e:
                return JSONResponse({"ok": False, "detail": str(e)}, status_code=422)
        return JSONResponse({"ok": True, **res})
