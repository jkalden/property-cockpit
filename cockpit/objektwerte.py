"""Values and measures per property (milestone 11), entered by the owner.

- A value (`wertansatz`) comes only from the owner: purchase price, appraisal, own estimate or another source, each
  with reference day, method and source. The cockpit never values a property itself (PLAN 3, "Kennzahlen"). A wrong
  value is cancelled with a reason, never edited; the latest value on or before a day counts.
- A measure (`massnahme`, repair or investment) is planned with the owner's cost figure and where it comes from
  (offer, estimate). Whether a measure is maintenance or an investment is the owner's classification, shown as such;
  for the tax return only the category of each receipt counts (`kategorie_zeile`). Actual costs are the receipts the
  owner links to the measure; the cockpit links nothing by itself.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import audit
from . import db as DB
from . import stammdaten as S
from . import vertraege as V

METHODEN = (("kaufpreis", "Kaufpreis"), ("gutachten", "Gutachten"), ("schaetzung", "eigene Schätzung"),
            ("sonstige", "sonstige Quelle"))
ARTEN = (("instandhaltung", "Instandhaltung"), ("investition", "Investition"), ("unklar", "unklar"))
STATUS = (("geplant", "geplant"), ("beauftragt", "beauftragt"), ("erledigt", "erledigt"), ("verworfen", "verworfen"))
_PERIODE = re.compile(r"\d{4}(-(0[1-9]|1[0-2]))?")


def _objekt(con, raw: Any, errors: dict) -> Optional[int]:
    s = str(raw or "").strip()
    if not s.isdigit() or con.execute("SELECT 1 FROM objekt WHERE id=? AND archiviert_am IS NULL",
                                      (int(s),)).fetchone() is None:
        errors["objekt_id"] = "bitte ein Objekt wählen"
        return None
    return int(s)


# ── values ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def wertansatz_neu(con, f: dict, actor: str = audit.OWNER) -> int:
    errors: dict[str, str] = {}
    oid = _objekt(con, f.get("objekt_id"), errors)
    try:
        stichtag = V._date(f.get("stichtag"), "stichtag")
        if stichtag is None:
            errors["stichtag"] = "Stichtag nötig"
    except S.Invalid as e:
        errors.update(e.errors)
        stichtag = None
    try:
        wert = V.cent(f.get("wert"), "wert")
        if wert is None or wert <= 0:
            errors["wert"] = "Betrag über 0 nötig"
    except S.Invalid as e:
        errors.update(e.errors)
        wert = None
    methode = (f.get("methode") or "").strip()
    if methode not in dict(METHODEN):
        errors["methode"] = "bitte wählen"
    quelle = (f.get("quelle") or "").strip()
    if not quelle:
        errors["quelle"] = "Quelle nötig (z. B. Kaufvertrag vom …, Gutachten von …, eigene Schätzung nach …)"
    if errors:
        raise S.Invalid(errors)
    with DB.tx(con):
        wid = con.execute("INSERT INTO wertansatz(objekt_id, stichtag, wert_cent, methode, quelle, created_at) "
                          "VALUES (?,?,?,?,?,?)", (oid, stichtag, wert, methode, quelle, DB.now_utc())).lastrowid
        audit.log(con, "wertansatz", actor=actor, tbl="objekt", row_id=oid,
                  after={"id": wid, "stichtag": stichtag, "wert_cent": wert, "methode": methode, "quelle": quelle})
    return wid


def wertansatz_stornieren(con, wid: int, grund: str, actor: str = audit.OWNER) -> None:
    r = con.execute("SELECT * FROM wertansatz WHERE id=? AND storniert_am IS NULL", (wid,)).fetchone()
    if r is None:
        raise S.Invalid({"wertansatz": "unbekannt oder schon storniert"})
    if not (grund or "").strip():
        raise S.Invalid({"grund": "bitte begründen"})
    with DB.tx(con):
        con.execute("UPDATE wertansatz SET storniert_am=?, storno_grund=? WHERE id=?",
                    (DB.now_utc(), grund.strip(), wid))
        audit.log(con, "wertansatz_storno", actor=actor, tbl="objekt", row_id=r["objekt_id"],
                  before=dict(r), after={"grund": grund.strip()})


def wertansaetze(con, oid: int) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM wertansatz WHERE objekt_id=? ORDER BY stichtag DESC, id DESC",
                                         (oid,))]


def wertansatz_am(con, oid: int, tag: str) -> Optional[dict]:
    r = con.execute("SELECT * FROM wertansatz WHERE objekt_id=? AND storniert_am IS NULL AND stichtag <= ? "
                    "ORDER BY stichtag DESC, id DESC LIMIT 1", (oid, tag)).fetchone()
    return dict(r) if r else None


# ── measures ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _clean_massnahme(con, f: dict) -> dict:
    errors: dict[str, str] = {}
    out: dict[str, Any] = {"objekt_id": _objekt(con, f.get("objekt_id"), errors)}
    raw = str(f.get("einheit_id") or "").strip()
    out["einheit_id"] = None
    if raw:
        e = con.execute("SELECT objekt_id FROM einheit WHERE id=?", (int(raw),)).fetchone() if raw.isdigit() else None
        if e is None or e[0] != out["objekt_id"]:
            errors["einheit_id"] = "gehört nicht zu diesem Objekt"
        else:
            out["einheit_id"] = int(raw)
    out["titel"] = (f.get("titel") or "").strip()
    if not out["titel"]:
        errors["titel"] = "Pflichtfeld"
    for key, choices in (("art", ARTEN), ("status", STATUS)):
        v = (f.get(key) or "").strip() or choices[0 if key == "status" else 2][0]
        if v not in dict(choices):
            errors[key] = "unbekannter Wert"
        out[key] = v
    p = (f.get("geplant_fuer") or "").strip()
    if p and not _PERIODE.fullmatch(p):
        errors["geplant_fuer"] = "Jahr (JJJJ) oder Monat (JJJJ-MM)"
    out["geplant_fuer"] = p or None
    try:
        out["kosten_plan_cent"] = V.cent(f.get("kosten_plan"), "kosten_plan")
    except S.Invalid as e:
        errors.update(e.errors)
    out["kosten_plan_quelle"] = (f.get("kosten_plan_quelle") or "").strip() or None
    if out.get("kosten_plan_cent") is not None and not out["kosten_plan_quelle"]:
        errors["kosten_plan_quelle"] = "woher stammt der Betrag (Angebot, eigene Schätzung …)?"
    try:
        out["erledigt_am"] = V._date(f.get("erledigt_am"), "erledigt_am")
    except S.Invalid as e:
        errors.update(e.errors)
    if out.get("status") == "erledigt" and not out.get("erledigt_am") and "erledigt_am" not in errors:
        errors["erledigt_am"] = "Datum nötig, wenn erledigt"
    out["notiz"] = (f.get("notiz") or "").strip() or None
    if errors:
        raise S.Invalid(errors)
    return out


def massnahme_neu(con, f: dict, actor: str = audit.OWNER) -> int:
    vals = _clean_massnahme(con, f)
    now = DB.now_utc()
    with DB.tx(con):
        mid = con.execute(f"INSERT INTO massnahme({', '.join(vals)}, created_at, updated_at) VALUES "
                          f"({', '.join('?' * len(vals))}, ?, ?)", (*vals.values(), now, now)).lastrowid
        audit.log(con, "anlegen", actor=actor, tbl="massnahme", row_id=mid, after=vals)
    return mid


def massnahme_aendern(con, mid: int, f: dict, actor: str = audit.OWNER) -> None:
    alt = get(con, mid)
    if alt is None:
        raise S.Invalid({"massnahme": "unbekannt"})
    vals = _clean_massnahme(con, f)
    if vals["objekt_id"] != alt["objekt_id"] and con.execute("SELECT 1 FROM beleg WHERE massnahme_id=?",
                                                             (mid,)).fetchone():
        raise S.Invalid({"objekt_id": "erst die zugeordneten Belege lösen"})
    with DB.tx(con):
        con.execute(f"UPDATE massnahme SET {', '.join(k + '=?' for k in vals)}, updated_at=? WHERE id=?",
                    (*vals.values(), DB.now_utc(), mid))
        audit.log(con, "aendern", actor=actor, tbl="massnahme", row_id=mid,
                  before={k: alt[k] for k in vals}, after=vals)


def get(con, mid: int) -> Optional[dict]:
    r = con.execute("SELECT m.*, o.kuerzel AS objekt, e.kuerzel AS einheit FROM massnahme m JOIN objekt o ON "
                    "o.id=m.objekt_id LEFT JOIN einheit e ON e.id=m.einheit_id WHERE m.id=?", (mid,)).fetchone()
    return dict(r) if r else None


def belege_der_massnahme(con, mid: int) -> list[dict]:
    """The receipts linked to a measure, with what the books say about each (gross, deductible input tax). Reads
    the books as they are: callers bring them up to date first (buecher.ableiten)."""
    out = []
    for b in con.execute("SELECT * FROM beleg WHERE massnahme_id=? AND storniert_am IS NULL ORDER BY datum, id",
                         (mid,)):
        d = dict(b)
        bu = con.execute("SELECT * FROM buchung WHERE quelle='beleg' AND quelle_id=? AND storniert_am IS NULL",
                         (b["id"],)).fetchone()
        d["gebucht"] = bu is not None
        d["vst_abziehbar_cent"] = bu["vst_abziehbar_cent"] if bu else None
        d["vst_regel"] = bu["vst_regel"] if bu else None
        d["vst_offen"] = bu is None or (bu["steuer"] == "vst" and bu["vst_abziehbar_cent"] is None)
        out.append(d)
    return out


def ist_kosten(con, mid: int) -> dict:
    """Linked receipts: gross sum, and the sum without deductible input tax where that is decided."""
    belege = belege_der_massnahme(con, mid)
    brutto = sum(b["brutto_cent"] or 0 for b in belege)
    offen = [b for b in belege if b["vst_offen"] or b["brutto_cent"] is None]
    ohne_vst = None if offen else sum((b["brutto_cent"] or 0) - (b["vst_abziehbar_cent"] or 0) for b in belege)
    return {"anzahl": len(belege), "brutto_cent": brutto, "ohne_vst_cent": ohne_vst, "offen": len(offen)}


def liste(con, objekt_id: Optional[int] = None, auch_abgeschlossen: bool = True) -> list[dict]:
    cond, args = [], []
    if objekt_id:
        cond.append("m.objekt_id=?")
        args.append(objekt_id)
    if not auch_abgeschlossen:
        cond.append("m.status IN ('geplant','beauftragt')")
    out = []
    for r in con.execute("SELECT m.*, o.kuerzel AS objekt, e.kuerzel AS einheit FROM massnahme m JOIN objekt o ON "
                         "o.id=m.objekt_id LEFT JOIN einheit e ON e.id=m.einheit_id"
                         + (" WHERE " + " AND ".join(cond) if cond else "")
                         + " ORDER BY m.status IN ('erledigt','verworfen'), coalesce(m.geplant_fuer, '9999'), m.id",
                         args):
        d = dict(r)
        d["ist"] = ist_kosten(con, d["id"])
        out.append(d)
    return out


def beleg_kandidaten(con, mid: int) -> list[dict]:
    """Receipts of the same property not linked to any measure; only shown, the owner picks."""
    m = get(con, mid)
    if m is None:
        return []
    return [dict(r) for r in con.execute(
        "SELECT id, datum, aussteller, brutto_cent, kategorie FROM beleg WHERE objekt_id=? AND massnahme_id IS NULL "
        "AND storniert_am IS NULL ORDER BY datum DESC, id DESC", (m["objekt_id"],))]


def beleg_zuordnen(con, mid: int, beleg_id: int, actor: str = audit.OWNER) -> None:
    if beleg_id not in {b["id"] for b in beleg_kandidaten(con, mid)}:
        raise S.Invalid({"beleg": "dieser Beleg gehört nicht zum Objekt der Maßnahme oder ist schon zugeordnet"})
    with DB.tx(con):
        con.execute("UPDATE beleg SET massnahme_id=? WHERE id=?", (mid, beleg_id))
        audit.log(con, "beleg_massnahme", actor=actor, tbl="beleg", row_id=beleg_id, after={"massnahme_id": mid})


def beleg_loesen(con, mid: int, beleg_id: int, actor: str = audit.OWNER) -> None:
    if con.execute("SELECT 1 FROM beleg WHERE id=? AND massnahme_id=?", (beleg_id, mid)).fetchone() is None:
        raise S.Invalid({"beleg": "nicht dieser Maßnahme zugeordnet"})
    with DB.tx(con):
        con.execute("UPDATE beleg SET massnahme_id=NULL WHERE id=?", (beleg_id,))
        audit.log(con, "beleg_massnahme", actor=actor, tbl="beleg", row_id=beleg_id, before={"massnahme_id": mid},
                  after={"massnahme_id": None})
