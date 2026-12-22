"""The tax-year CSV of mail-to-ledger (the owner's trading bookkeeping), imported for a person's income overview.

mail-to-ledger exports every confirmed money movement of a year with its own category, in EUR at the ECB rate of the
payment date (or the amount actually charged), and on purpose without any tax treatment. The cockpit takes the file
as it is:
- the header must be exactly the column list of mail-to-ledger's `books/export.py` (COLUMNS below, read on
  02.12.2026); any other file is refused, nothing is guessed from a different layout;
- both variants are read: "std" (comma, decimal point) and "de" (semicolon, decimal comma, UTF-8 with BOM);
- a line without an EUR amount, with a date outside the chosen year or an unknown direction makes the whole file
  refused, with the line numbers;
- which kind of income this is for the tax return is the owner's answer (erklaerungen: `einkunftsart_handel`).
A newer import for the same person and year replaces the older one (kept, marked as replaced).
"""
from __future__ import annotations

import csv
import hashlib
import io
from decimal import Decimal, InvalidOperation
from typing import Optional

from . import audit
from . import db as DB
from . import stammdaten as S

COLUMNS = ("paid_on", "event_on", "direction", "category", "description", "firm", "product", "logins", "chain",
           "currency", "amount_orig", "usd", "ecb_usd_per_eur", "ecb_rate_date", "eur_ecb", "eur_actual",
           "eur_used", "eur_signed", "method", "method_detail", "receipts", "payment_id", "line_id", "confirmed_at",
           "note")
MAX_BYTES = 5 * 1024 * 1024


class MlFehler(ValueError):
    pass


def _ent(s: str) -> str:
    """mail-to-ledger prefixes text that Excel would read as a formula with a quote; take it off again."""
    return s[1:] if s[:1] == "'" and s[1:2] in ("=", "+", "-", "@", "\t", "\r") else s


def lesen(data: bytes, jahr: int) -> list[dict]:
    if len(data) > MAX_BYTES:
        raise MlFehler("Die Datei ist größer als 5 MB.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise MlFehler("Die Datei ist nicht UTF-8 (so schreibt mail-to-ledger).")
    erste = text.split("\n", 1)[0]
    delim = ";" if erste.count(";") > erste.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows or tuple(c.strip() for c in rows[0]) != COLUMNS:
        raise MlFehler("Die Kopfzeile passt nicht zum Jahresexport von mail-to-ledger (Spalten paid_on … note).")
    idx = {c: i for i, c in enumerate(COLUMNS)}
    out, fehler = [], []
    for nr, r in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in r):
            continue
        if len(r) != len(COLUMNS):
            fehler.append(f"Zeile {nr}: {len(r)} statt {len(COLUMNS)} Spalten")
            continue
        tag, richtung, betrag = r[idx["paid_on"]], r[idx["direction"]], r[idx["eur_signed"]].strip()
        if not (len(tag) == 10 and tag[:4] == str(jahr)):
            fehler.append(f"Zeile {nr}: Zahltag {tag!r} liegt nicht in {jahr}")
            continue
        if richtung not in ("in", "out"):
            fehler.append(f"Zeile {nr}: Richtung {richtung!r}")
            continue
        try:
            d = Decimal(betrag.replace(",", ".") if delim == ";" else betrag)
            if d != d.quantize(Decimal("0.01")):
                raise InvalidOperation
        except InvalidOperation:
            fehler.append(f"Zeile {nr}: kein EUR-Betrag ({betrag!r})")
            continue
        out.append({"paid_on": tag, "direction": richtung, "category": r[idx["category"]] or "(ohne)",
                    "description": _ent(r[idx["description"]])[:300], "eur_cent": int(d * 100),
                    "payment_id": r[idx["payment_id"]], "line_id": r[idx["line_id"]]})
    if fehler:
        raise MlFehler("Nicht eingelesen: " + "; ".join(fehler[:10]) + (" …" if len(fehler) > 10 else ""))
    return out


def importieren(con, rt: int, jahr: int, data: bytes, dateiname: str, actor: str = audit.OWNER) -> dict:
    r = con.execute("SELECT art FROM rechtstraeger WHERE id=?", (rt,)).fetchone()
    if r is None:
        raise S.Invalid({"rechtstraeger_id": "unbekannt"})
    zeilen = lesen(data, jahr)
    sha = hashlib.sha256(data).hexdigest()
    with DB.tx(con):
        con.execute("UPDATE ml_import SET ersetzt_am=? WHERE rechtstraeger_id=? AND jahr=? AND ersetzt_am IS NULL",
                    (DB.now_utc(), rt, jahr))
        iid = con.execute("INSERT INTO ml_import(rechtstraeger_id, jahr, dateiname, sha256, zeilen, created_at) "
                          "VALUES (?,?,?,?,?,?)", (rt, jahr, dateiname, sha, len(zeilen), DB.now_utc())).lastrowid
        for z in zeilen:
            con.execute("INSERT INTO ml_zeile(import_id, paid_on, direction, category, description, eur_cent, "
                        "payment_id, line_id) VALUES (?,?,?,?,?,?,?,?)",
                        (iid, z["paid_on"], z["direction"], z["category"], z["description"], z["eur_cent"],
                         z["payment_id"], z["line_id"]))
        audit.log(con, "ml_import", actor=actor, tbl="rechtstraeger", row_id=rt,
                  note=f"{jahr}: {len(zeilen)} Zeilen aus {dateiname}")
    return {"zeilen": len(zeilen), "import_id": iid}


def summen(con, rt: int, jahr: int) -> Optional[dict]:
    """The current import: totals per category and direction, net, and the lines."""
    imp = con.execute("SELECT * FROM ml_import WHERE rechtstraeger_id=? AND jahr=? AND ersetzt_am IS NULL",
                      (rt, jahr)).fetchone()
    if imp is None:
        return None
    zeilen = [dict(r) for r in con.execute("SELECT * FROM ml_zeile WHERE import_id=? ORDER BY paid_on, id",
                                           (imp["id"],))]
    kat: dict[tuple, int] = {}
    for z in zeilen:
        kat[(z["direction"], z["category"])] = kat.get((z["direction"], z["category"]), 0) + z["eur_cent"]
    return {"import": dict(imp), "zeilen": zeilen,
            "kategorien": [{"richtung": k[0], "kategorie": k[1], "cent": v} for k, v in sorted(kat.items())],
            "einnahmen": sum(z["eur_cent"] for z in zeilen if z["eur_cent"] > 0),
            "ausgaben": sum(z["eur_cent"] for z in zeilen if z["eur_cent"] < 0),
            "netto": sum(z["eur_cent"] for z in zeilen)}
