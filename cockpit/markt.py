"""Market data (milestone 12): market points from allowed sources only (Grundregel 8).

- The allowed sources and series are in config/markt.yaml, each with its licence and attribution and whether it may
  be fetched automatically. A source not in the catalog is refused, and so is anything that names a property portal
  whose terms forbid automated queries or storing their data (`verboten` in the catalog). A new source is added only
  after its terms were checked and the owner agreed (PLAN 4.5).
- By hand: the owner enters a point with source, title, reference day, value or range, unit and where he found it.
- Automatically: the n8n check run fetches a catalog series and delivers the source's RAW answer through a signed hook
  (`POST /api/hooks/markt`). The app parses it here, in tested code, and writes a point only for a new reference day
  or a revised value (the old one is cancelled with a reason). An unchanged answer (same SHA-256 as the last
  successful delivery) writes nothing.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Optional

import yaml

from . import audit, paths
from . import db as DB
from . import stammdaten as S
from . import vertraege as V

KATALOG = paths.PKG_DIR / "config" / "markt.yaml"
EINHEITEN = (("eur_m2_monat", "€/m² und Monat"), ("eur_m2", "€/m²"), ("index", "Index"), ("prozent", "%"),
             ("eur", "€"))
MAX_BYTES = 2_000_000


class MarktFehler(ValueError):
    pass


@lru_cache(maxsize=1)
def katalog() -> dict:
    with open(KATALOG, encoding="utf-8") as f:
        return yaml.safe_load(f)


def quellen() -> dict[str, dict]:
    return {q["id"]: q for q in katalog()["quellen"]}


def reihen() -> dict[str, dict]:
    return {r["id"]: r for r in katalog().get("reihen", [])}


def verboten_in(text: str) -> Optional[str]:
    """The name of a forbidden source if `text` mentions one (portal names and domains, case-insensitive)."""
    t = (text or "").lower()
    for v in katalog().get("verboten", []):
        if any(m in t for m in v["merkmale"]):
            return v["name"]
    return None


def lizenzvermerk(q: dict, jahr: Optional[str] = None) -> str:
    text = q["namensnennung"].replace("{jahr}", jahr or "")
    return f"{text} · {q['lizenz']}"


def _dec(raw, name: str, errors: dict) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        d = S.parse_decimal(s.replace("€", "").replace("%", "").strip())
    except InvalidOperation:
        errors[name] = "keine Zahl"
        return None
    return format(d.normalize(), "f")


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9äöüß]+", "-", text.lower()).strip("-")
    return s[:80] or "reihe"


# ── by hand ────────────────────────────────────────────────────────────────────────────────────────────────────────

def erfassen(con, f: dict, demo: bool = False, actor: str = audit.OWNER) -> int:
    errors: dict[str, str] = {}
    q = quellen().get((f.get("quelle") or "").strip())
    if q is None:
        errors["quelle"] = "nur Quellen aus dem Katalog (config/markt.yaml)"
    elif q.get("nur_demo") and not demo:
        errors["quelle"] = "erfundene Beispielquelle, nur in der Demo"
    titel = (f.get("titel") or "").strip()
    if not titel:
        errors["titel"] = "Pflichtfeld (was genau, z. B. Lage, Baujahr, Größe)"
    fundstelle = (f.get("fundstelle") or "").strip()
    if not fundstelle:
        errors["fundstelle"] = "wo steht der Wert (Bericht und Seite, Tabelle, Link)?"
    for feld, text in (("titel", titel), ("fundstelle", fundstelle)):
        v = verboten_in(text)
        if v:
            errors[feld] = f"{v}: Übernahme in eine eigene Datenbank laut Nutzungsbedingungen nicht erlaubt"
    try:
        stichtag = V._date(f.get("stichtag"), "stichtag")
        if stichtag is None:
            errors["stichtag"] = "Stichtag nötig"
    except S.Invalid as e:
        errors.update(e.errors)
        stichtag = None
    try:
        veroeffentlicht = V._date(f.get("veroeffentlicht_am"), "veroeffentlicht_am")
    except S.Invalid as e:
        errors.update(e.errors)
        veroeffentlicht = None
    wert = _dec(f.get("wert"), "wert", errors)
    von = _dec(f.get("spanne_von"), "spanne_von", errors)
    bis = _dec(f.get("spanne_bis"), "spanne_bis", errors)
    if wert is None and (von is None or bis is None) and not {"wert", "spanne_von", "spanne_bis"} & set(errors):
        errors["wert"] = "Wert oder Spanne (von und bis) nötig"
    if von is not None and bis is not None and Decimal(von) > Decimal(bis):
        errors["spanne_bis"] = "liegt unter „von“"
    einheit = (f.get("einheit") or "").strip()
    if einheit not in dict(EINHEITEN):
        errors["einheit"] = "bitte wählen"
    objekt_id = None
    raw = str(f.get("objekt_id") or "").strip()
    if raw:
        if raw.isdigit() and con.execute("SELECT 1 FROM objekt WHERE id=?", (int(raw),)).fetchone():
            objekt_id = int(raw)
        else:
            errors["objekt_id"] = "unbekannt"
    reihe = slug(titel)
    if not errors and con.execute(
            "SELECT 1 FROM marktpunkt WHERE quelle=? AND reihe=? AND stichtag=? AND coalesce(objekt_id, 0)=? AND "
            "storniert_am IS NULL", (q["id"], reihe, stichtag, objekt_id or 0)).fetchone():
        errors["stichtag"] = "diesen Punkt gibt es schon; zum Korrigieren erst stornieren"
    if errors:
        raise S.Invalid(errors)
    with DB.tx(con):
        pid = con.execute(
            "INSERT INTO marktpunkt(quelle, reihe, titel, stichtag, veroeffentlicht_am, wert, spanne_von, spanne_bis, "
            "einheit, objekt_id, fundstelle, lizenz, erfasst, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (q["id"], reihe, titel, stichtag, veroeffentlicht, wert, von, bis, einheit, objekt_id, fundstelle,
             lizenzvermerk(q, (veroeffentlicht or stichtag)[:4]), "hand", DB.now_utc())).lastrowid
        audit.log(con, "marktpunkt", actor=actor, tbl="marktpunkt", row_id=pid,
                  after={"quelle": q["id"], "titel": titel, "stichtag": stichtag, "wert": wert,
                         "spanne": [von, bis], "einheit": einheit})
    return pid


def stornieren(con, pid: int, grund: str, actor: str = audit.OWNER) -> None:
    r = con.execute("SELECT * FROM marktpunkt WHERE id=? AND storniert_am IS NULL", (pid,)).fetchone()
    if r is None:
        raise S.Invalid({"marktpunkt": "unbekannt oder schon storniert"})
    if not (grund or "").strip():
        raise S.Invalid({"grund": "bitte begründen"})
    with DB.tx(con):
        con.execute("UPDATE marktpunkt SET storniert_am=?, storno_grund=? WHERE id=?", (DB.now_utc(), grund.strip(),
                                                                                      pid))
        audit.log(con, "marktpunkt_storno", actor=actor, tbl="marktpunkt", row_id=pid, after={"grund": grund.strip()})


def liste(con, storniert: bool = False) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT m.*, o.kuerzel AS objekt FROM marktpunkt m LEFT JOIN objekt o ON o.id=m.objekt_id"
        + ("" if storniert else " WHERE m.storniert_am IS NULL")
        + " ORDER BY m.quelle, m.titel, m.stichtag DESC")]


def reihe_werte(con, quelle: str, reihe: str) -> list[tuple[str, Decimal]]:
    return [(r["stichtag"], Decimal(r["wert"])) for r in con.execute(
        "SELECT stichtag, wert FROM marktpunkt WHERE quelle=? AND reihe=? AND storniert_am IS NULL AND wert IS NOT NULL "
        "ORDER BY stichtag", (quelle, reihe))]


# ── delivered by the check run ─────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Wert:
    stichtag: str            # ISO day: first day of the month / quarter / year the value is for
    wert: Decimal


def _periode(text: str) -> str:
    """"2026-10" -> "2026-10-01", "2026-Q3" -> "2026-07-01", "2026" -> "2026-01-01". Anything else is refused."""
    t = text.strip()
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", t):
        return f"{t}-01"
    m = re.fullmatch(r"(\d{4})-Q([1-4])", t)
    if m:
        return f"{m.group(1)}-{(int(m.group(2)) - 1) * 3 + 1:02d}-01"
    if re.fullmatch(r"\d{4}", t):
        return f"{t}-01-01"
    raise MarktFehler(f"Zeitangabe nicht lesbar: {t[:20]}")


def _bbk_sdmx_csv(text: str, r: dict) -> list[Wert]:
    """Bundesbank SDMX web service, format=sdmx_csv: ";"-separated with a header row. Checked: the columns BBK_ID,
    TIME_PERIOD and OBS_VALUE exist, every row is the configured series, values use "." as decimal point. A row
    without a value is skipped (the series has a gap there), not filled."""
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
    if not rows or not {"BBK_ID", "TIME_PERIOD", "OBS_VALUE"} <= set(rows[0]):
        raise MarktFehler("Spalten BBK_ID, TIME_PERIOD, OBS_VALUE fehlen")
    out = []
    for row in rows:
        if row["BBK_ID"] != r["schluessel"]:
            raise MarktFehler(f"fremde Reihe in der Antwort: {row['BBK_ID'][:60]}")
        v = (row["OBS_VALUE"] or "").strip()
        if not v:
            continue
        if not re.fullmatch(r"-?\d+(\.\d+)?", v):
            raise MarktFehler(f"Wert nicht lesbar: {v[:20]}")
        out.append(Wert(_periode(row["TIME_PERIOD"]), Decimal(v)))
    return out


PARSER: dict = {"bbk_sdmx_csv": _bbk_sdmx_csv}     # format name -> fn(text, reihe_cfg) -> list[Wert]
ROH = "roh"                    # a catalog series whose answer is kept as a file until a parser is built from it


def einspielen(con, reihe_id: str, inhalt: str, actor: str = audit.SYSTEM, ablage=None) -> dict:
    """Take a raw answer for a catalog series: record the delivery, parse it, write new or revised points only.
    A series with format "roh" has no parser yet: its answer is saved under `ablage` (a folder in the data folder)
    so the parser can be written from a real answer instead of a guess (Grundregel 1)."""
    r = reihen().get(reihe_id)
    if r is None:
        raise MarktFehler("unbekannte Reihe")
    q = quellen()[r["quelle"]]
    if not q.get("automatisch") or not r.get("automatisch", True):
        raise MarktFehler("diese Reihe ist nicht für den automatischen Abruf freigegeben")
    roh = inhalt.encode("utf-8")
    if len(roh) > MAX_BYTES:
        raise MarktFehler("Antwort zu groß")
    sha = hashlib.sha256(roh).hexdigest()
    letzte = con.execute("SELECT sha256 FROM markt_abruf WHERE reihe=? AND fehler IS NULL ORDER BY id DESC LIMIT 1",
                         (reihe_id,)).fetchone()
    with DB.tx(con):
        aid = con.execute("INSERT INTO markt_abruf(quelle, reihe, at, sha256, bytes) VALUES (?,?,?,?,?)",
                          (q["id"], reihe_id, DB.now_utc(), sha, len(roh))).lastrowid
    if letzte is not None and letzte[0] == sha:
        audit.log(con, "markt_abruf", actor=actor, note=f"{reihe_id}: unverändert")
        return {"reihe": reihe_id, "neu": 0, "geaendert": 0, "unveraendert": True}
    if r["format"] == ROH:
        if ablage is None:
            msg = "noch kein Parser für diese Reihe; Antwort nicht gespeichert"
        else:
            from pathlib import Path
            ziel = Path(ablage)
            ziel.mkdir(parents=True, exist_ok=True)
            datei = ziel / f"{reihe_id}-{sha[:12]}.txt"
            datei.write_text(inhalt, encoding="utf-8")
            msg = f"noch kein Parser: Antwort gespeichert als {datei.name}"
        with DB.tx(con):
            con.execute("UPDATE markt_abruf SET fehler=? WHERE id=?", (msg, aid))
        raise MarktFehler(msg)
    try:
        werte = PARSER[r["format"]](inhalt, r)
        if not werte:
            raise MarktFehler("keine Werte in der Antwort")
    except (MarktFehler, KeyError, ValueError, InvalidOperation) as e:
        msg = str(e) if isinstance(e, MarktFehler) else f"Antwort nicht lesbar ({type(e).__name__})"
        with DB.tx(con):
            con.execute("UPDATE markt_abruf SET fehler=? WHERE id=?", (msg, aid))
        raise MarktFehler(msg) from None
    neu = geaendert = 0
    with DB.tx(con):
        for w in werte:
            wert = format(w.wert.normalize(), "f")
            alt = con.execute("SELECT * FROM marktpunkt WHERE quelle=? AND reihe=? AND stichtag=? AND objekt_id IS NULL "
                              "AND storniert_am IS NULL", (q["id"], reihe_id, w.stichtag)).fetchone()
            if alt is not None and Decimal(alt["wert"]) == w.wert:
                continue
            if alt is not None:
                con.execute("UPDATE marktpunkt SET storniert_am=?, storno_grund=? WHERE id=?",
                            (DB.now_utc(), "von der Quelle revidiert", alt["id"]))
                geaendert += 1
            else:
                neu += 1
            con.execute(
                "INSERT INTO marktpunkt(quelle, reihe, titel, stichtag, veroeffentlicht_am, wert, einheit, fundstelle, "
                "lizenz, erfasst, abruf_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (q["id"], reihe_id, r["titel"], w.stichtag, None, wert, r["einheit"], r.get("fundstelle"),
                 lizenzvermerk(q, w.stichtag[:4]), "abruf", aid, DB.now_utc()))
        con.execute("UPDATE markt_abruf SET neu=?, geaendert=? WHERE id=?", (neu, geaendert, aid))
        audit.log(con, "markt_abruf", actor=actor, note=f"{reihe_id}: {neu} neu, {geaendert} revidiert")
    return {"reihe": reihe_id, "neu": neu, "geaendert": geaendert, "unveraendert": False}


def abrufe(con, anzahl: int = 20) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM markt_abruf ORDER BY id DESC LIMIT ?", (anzahl,))]


UEBERFAELLIG_TAGE = 21        # the check run is every 14 days


def hinweise(con, jetzt: Optional[str] = None) -> list[S.Hinweis]:
    """A warning when the check run stopped delivering, once it has delivered at least once; and failed deliveries."""
    from datetime import datetime, timedelta, timezone
    jetzt_dt = datetime.fromisoformat(jetzt) if jetzt else datetime.now(timezone.utc)
    out = []
    letzte = letzter_abruf(con)
    if letzte is not None and datetime.fromisoformat(letzte["at"]) < jetzt_dt - timedelta(days=UEBERFAELLIG_TAGE):
        out.append(S.Hinweis(f"Markt-Prüflauf: letzte Lieferung am {letzte['at'][:10]}; n8n prüfen", "/markt"))
    for r in con.execute("SELECT reihe, fehler, at FROM markt_abruf a WHERE fehler IS NOT NULL AND id = (SELECT max(id) "
                         "FROM markt_abruf b WHERE b.reihe=a.reihe)"):
        out.append(S.Hinweis(f"Markt-Prüflauf {r['reihe']}: {r['fehler']} ({r['at'][:10]})", "/markt"))
    return out


def letzter_abruf(con) -> Optional[dict]:
    r = con.execute("SELECT * FROM markt_abruf ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


# ── charts (server-rendered SVG, no JavaScript) ────────────────────────────────────────────────────────────────────

def _runde_schritte(lo: Decimal, hi: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """A round step and the axis range [unten, oben] covering lo..hi with three or four steps."""
    spanne = (hi - lo) or abs(hi) or Decimal(1)
    roh = spanne / 3
    basis = Decimal(1).scaleb(roh.adjusted())            # the power of ten at or below roh
    schritt = basis * 10
    for f in (1, 2, Decimal("2.5"), 5, 10):
        if basis * f >= roh:
            schritt = basis * f
            break
    unten = (lo / schritt).to_integral_value(rounding="ROUND_FLOOR") * schritt
    oben = (hi / schritt).to_integral_value(rounding="ROUND_CEILING") * schritt
    if oben == unten:
        oben = unten + schritt
    return schritt, unten, oben


def linie(werte: list[tuple[str, Decimal]], breite: int = 560, hoehe: int = 160) -> dict:
    """Geometry for one line (2 px), a recessive grid with labels, an end dot and a native tooltip per point."""
    links, rechts, oben_r, unten_r = 52, 12, 8, 22
    pw, ph = breite - links - rechts, hoehe - oben_r - unten_r
    if not werte:
        return {"leer": True, "breite": breite, "hoehe": hoehe}
    lo, hi = min(w for _, w in werte), max(w for _, w in werte)
    schritt, unten, oben = _runde_schritte(lo, hi)
    n = len(werte)

    def y(v: Decimal) -> float:
        return round(oben_r + ph - float((v - unten) / (oben - unten)) * ph, 1)

    def x(i: int) -> float:
        return round(links + (pw * i / (n - 1) if n > 1 else pw / 2), 1)

    punkte = [{"x": x(i), "y": y(v), "stichtag": s, "wert": v} for i, (s, v) in enumerate(werte)]
    stellen = max(0, -schritt.normalize().as_tuple().exponent)        # the grid labels share one precision
    gitter = []
    k = unten
    while k <= oben:
        gitter.append({"y": y(k), "wert": k.quantize(Decimal(1).scaleb(-stellen))})
        k += schritt
    beschriftung = [punkte[0], punkte[-1]] if n > 1 else punkte
    return {"leer": False, "breite": breite, "hoehe": hoehe, "links": links, "rechts": breite - rechts,
            "basis": oben_r + ph, "pfad": " ".join(f"{p['x']},{p['y']}" for p in punkte), "punkte": punkte,
            "gitter": gitter, "achse": beschriftung, "letzter": punkte[-1]}


def spanne_geo(von: Decimal, bis: Decimal, eigen: Optional[Decimal], breite: int = 560) -> dict:
    """A horizontal range bar (the market range) with a marker for the own value, on a shared scale from 0."""
    links, rechts = 8, 8
    hoechst = max([bis] + ([eigen] if eigen is not None else []))
    _, _, oben = _runde_schritte(Decimal(0), hoechst)
    pw = breite - links - rechts

    def x(v: Decimal) -> float:
        return round(links + float(v / oben) * pw, 1)

    return {"breite": breite, "x_von": x(von), "x_bis": x(bis), "w": round(x(bis) - x(von), 1),
            "x_eigen": x(eigen) if eigen is not None else None, "oben": oben, "x_null": links, "x_max": x(oben),
            "ende_frei": x(oben) - x(bis) > 90}          # room for the scale end label next to "bis"
