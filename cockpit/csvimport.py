"""Importing account statements from a bank's CSV export.

The cockpit does not assume any bank's format. On the first import for an account the owner says which column is
what (date, amount or debit/credit, payer, payer IBAN, purpose); that profile is stored per account together with the
header row it was made for. A later file with a different header asks again instead of reading the wrong columns.

The file is untrusted input: at most 5 MB, decoded as UTF-8 or Windows-1252, parsed with the csv module, every value
kept as text and shown escaped. Until the owner confirms, it waits in the data folder's tmp/ (on the encrypted
drive) and is deleted after the import or after a day.

Duplicates (`einfuegen`, shared with bank downloads): a line counts as present when the account already holds as
many lines with the same booking day and amount as the file has up to it. Payer and purpose are not compared, since
CSV exports and FinTS write them differently. Overlapping exports and downloads add every line once; two genuinely
equal payments on one day are both kept. Map the BOOKING day, not the value date, or the same payment can arrive twice.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from . import audit, paths
from . import db as DB
from . import stammdaten as S

MAX_BYTES = 5 * 1024 * 1024
FELDER = (("datum", "Buchungstag"), ("betrag", "Betrag (mit Vorzeichen)"), ("haben", "Haben / Eingang"),
          ("soll", "Soll / Ausgang"), ("gegenseite", "Auftraggeber / Empfänger"), ("gegen_iban", "IBAN Gegenseite"),
          ("zweck", "Verwendungszweck"))
DATUMSFORMATE = (("dmy", "TT.MM.JJJJ"), ("dmy2", "TT.MM.JJ"), ("iso", "JJJJ-MM-TT"))


class CsvFehler(ValueError):
    pass


def decode(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise CsvFehler("die Datei ist weder UTF-8 noch Windows-1252")


def sniff(text: str) -> str:
    lines = [l for l in text.splitlines()[:30] if l.strip()]
    best, score = ";", -1
    for d in (";", ",", "\t"):
        counts = [l.count(d) for l in lines]
        s = max(counts) if counts else 0
        if s > score:
            best, score = d, s
    return best


def rows_of(text: str, delim: str) -> list[list[str]]:
    return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]


def kopf(row: list[str]) -> str:
    return "|".join(c.strip().lower() for c in row)


def guess_header(rows: list[list[str]]) -> int:
    """Index of the first row with at least three non-empty cells – only a suggestion the owner confirms."""
    for i, r in enumerate(rows[:40]):
        if sum(1 for c in r if c) >= 3:
            return i
    return 0


@dataclass
class Profil:
    kopfzeile: int
    spalten: dict                     # feld -> column index (int) or None
    datumsformat: str
    dezimal: str                      # "," or "."
    trennzeichen: str = ";"
    kodierung: str = "utf-8-sig"
    kopf: str = ""

    def to_row(self) -> dict:
        return {"kopf": self.kopf, "trennzeichen": self.trennzeichen, "kodierung": self.kodierung,
                "kopfzeile": self.kopfzeile, "spalten_json": json.dumps(self.spalten), "datumsformat": self.datumsformat,
                "dezimal": self.dezimal}


def profil_of(con, konto_id: int) -> Optional[Profil]:
    r = con.execute("SELECT * FROM csv_profil WHERE konto_id=?", (konto_id,)).fetchone()
    if r is None:
        return None
    return Profil(r["kopfzeile"], json.loads(r["spalten_json"]), r["datumsformat"], r["dezimal"], r["trennzeichen"],
                  r["kodierung"], r["kopf"])


def save_profil(con, konto_id: int, p: Profil) -> None:
    row = p.to_row()
    with DB.tx(con):
        con.execute("INSERT INTO csv_profil(konto_id, kopf, trennzeichen, kodierung, kopfzeile, spalten_json, "
                    "datumsformat, dezimal, updated_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(konto_id) DO UPDATE SET "
                    "kopf=excluded.kopf, trennzeichen=excluded.trennzeichen, kodierung=excluded.kodierung, "
                    "kopfzeile=excluded.kopfzeile, spalten_json=excluded.spalten_json, "
                    "datumsformat=excluded.datumsformat, dezimal=excluded.dezimal, updated_at=excluded.updated_at",
                    (konto_id, *row.values(), DB.now_utc()))
        audit.log(con, "csv_profil", actor=audit.OWNER, tbl="konto", row_id=konto_id,
                  after={k: v for k, v in row.items() if k != "kopf"})


def profil_from_form(f: dict, rows: list[list[str]], trennzeichen: str, kodierung: str) -> Profil:
    errors = {}
    try:
        kz = int(f.get("kopfzeile", ""))
        if not 0 <= kz < len(rows):
            raise ValueError
    except ValueError:
        raise S.Invalid({"kopfzeile": "ungültige Zeile"})
    width = len(rows[kz])
    spalten: dict = {}
    for name, _ in FELDER:
        raw = (f.get(name) or "").strip()
        if raw == "":
            spalten[name] = None
            continue
        if not raw.isdigit() or int(raw) >= width:
            errors[name] = "ungültige Spalte"
        else:
            spalten[name] = int(raw)
    if spalten.get("datum") is None:
        errors["datum"] = "Pflichtfeld"
    if spalten.get("betrag") is None and spalten.get("haben") is None:
        errors["betrag"] = "Betrag oder Haben-Spalte nötig"
    if (f.get("datumsformat") or "") not in dict(DATUMSFORMATE):
        errors["datumsformat"] = "bitte wählen"
    if (f.get("dezimal") or "") not in (",", "."):
        errors["dezimal"] = "bitte wählen"
    if errors:
        raise S.Invalid(errors)
    return Profil(kz, spalten, f["datumsformat"], f["dezimal"], trennzeichen, kodierung, kopf(rows[kz]))


def parse_betrag(raw: str, dezimal: str) -> int:
    s = (raw or "").replace("€", "").replace("EUR", "").replace(" ", "").replace(" ", "").strip()
    neg = s.startswith("-") or s.endswith("-")
    s = s.strip("+-")
    if dezimal == ",":
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", s):
        raise ValueError(f"kein Betrag: {raw!r}")
    c = int((Decimal(s) * 100).to_integral_value())
    return -c if neg else c


def parse_datum(raw: str, fmt: str) -> str:
    s = (raw or "").strip()
    try:
        if fmt == "iso":
            return date.fromisoformat(s).isoformat()
        m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})", s)
        if not m or (fmt == "dmy" and len(m.group(3)) != 4) or (fmt == "dmy2" and len(m.group(3)) != 2):
            raise ValueError
        y = int(m.group(3)) + (2000 if fmt == "dmy2" else 0)
        return date(y, int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        raise ValueError(f"kein Datum: {raw!r}")


@dataclass
class Zeile:
    nr: int
    buchungstag: str
    betrag_cent: int
    gegenseite: str
    gegen_iban: str
    zweck: str


@dataclass
class Ergebnis:
    zeilen: list[Zeile] = field(default_factory=list)
    fehler: list[tuple[int, str]] = field(default_factory=list)


def parse(rows: list[list[str]], p: Profil) -> Ergebnis:
    out = Ergebnis()
    sp = p.spalten

    def cell(r, name) -> str:
        i = sp.get(name)
        return r[i] if i is not None and i < len(r) else ""

    for nr, r in enumerate(rows[p.kopfzeile + 1:], start=p.kopfzeile + 2):
        if not any(c.strip() for c in r):
            continue
        try:
            tag = parse_datum(cell(r, "datum"), p.datumsformat)
            if sp.get("betrag") is not None:
                betrag = parse_betrag(cell(r, "betrag"), p.dezimal)
            else:
                haben = cell(r, "haben")
                soll = cell(r, "soll")
                betrag = parse_betrag(haben, p.dezimal) if haben.strip() else -abs(parse_betrag(soll, p.dezimal))
        except ValueError as e:
            # trailing summary lines ("Kontostand ...") end up here; the owner sees each one
            out.fehler.append((nr, str(e)))
            continue
        out.zeilen.append(Zeile(nr, tag, betrag, cell(r, "gegenseite")[:200], cell(r, "gegen_iban")[:40],
                                cell(r, "zweck")[:500]))
    return out


def _hash(konto_id: int, z: Zeile, n: int) -> str:
    key = "\x1f".join([str(konto_id), z.buchungstag, str(z.betrag_cent), "#", str(n)])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def importieren(con, konto_id: int, ergebnis: Ergebnis, dateiname: str, sha: str) -> dict:
    """Add the lines that are not there yet. A line is "there" when the account already holds as many lines with the
    same booking day and amount: CSV exports and FinTS write payer and purpose differently, so text is not compared.
    Two genuinely equal payments on one day are both kept, and an overlapping import adds nothing."""
    return einfuegen(con, konto_id, ergebnis.zeilen, dateiname, sha, len(ergebnis.fehler), actor=audit.OWNER)


def einfuegen(con, konto_id: int, zeilen: list[Zeile], herkunft: str, sha: str, fehler: int = 0,
              actor: str = audit.OWNER) -> dict:
    """The one way lines enter `umsatz`, for CSV files and bank downloads alike (see `importieren`)."""
    neu = doppelt = 0
    gezaehlt: dict[tuple, int] = {}
    vorher: dict[tuple, int] = {}
    with DB.tx(con):
        iid = con.execute("INSERT INTO umsatz_import(konto_id, dateiname, sha256, zeilen, neu, doppelt, created_at) "
                          "VALUES (?,?,?,?,0,0,?)", (konto_id, herkunft, sha, len(zeilen), DB.now_utc())).lastrowid
        for z in zeilen:
            ident = (z.buchungstag, z.betrag_cent)
            if ident not in vorher:
                vorher[ident] = con.execute("SELECT count(*) FROM umsatz WHERE konto_id=? AND buchungstag=? "
                                            "AND betrag_cent=?", (konto_id, *ident)).fetchone()[0]
            n = gezaehlt.get(ident, 0)
            gezaehlt[ident] = n + 1
            if n < vorher[ident]:
                doppelt += 1
                continue
            con.execute("INSERT INTO umsatz(konto_id, buchungstag, betrag_cent, gegenseite, gegen_iban, zweck, hash, "
                        "import_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (konto_id, z.buchungstag, z.betrag_cent, z.gegenseite or None,
                         z.gegen_iban.replace(" ", "") or None, z.zweck or None, _hash(konto_id, z, n), iid,
                         DB.now_utc()))
            neu += 1
        con.execute("UPDATE umsatz_import SET neu=?, doppelt=? WHERE id=?", (neu, doppelt, iid))
        audit.log(con, "umsatz_import", actor=actor, tbl="konto", row_id=konto_id,
                  note=f"{herkunft}: {neu} neu, {doppelt} schon vorhanden, {fehler} nicht lesbar")
    return {"neu": neu, "doppelt": doppelt, "fehler": fehler}


# ── waiting files ──────────────────────────────────────────────────────────────────────────────────────────────────

def _tmp(lay: paths.Layout, token: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", token or ""):
        raise CsvFehler("unbekannter Import")
    return lay.tmp / f"import-{token}.csv"


def ablegen(lay: paths.Layout, data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise CsvFehler("die Datei ist größer als 5 MB")
    if not data.strip():
        raise CsvFehler("die Datei ist leer")
    aufraeumen(lay)
    token = secrets.token_urlsafe(24)
    _tmp(lay, token).write_bytes(data)
    return token


def lesen(lay: paths.Layout, token: str) -> bytes:
    p = _tmp(lay, token)
    if not p.exists():
        raise CsvFehler("die hochgeladene Datei ist nicht mehr da; bitte neu hochladen")
    return p.read_bytes()


def loeschen(lay: paths.Layout, token: str) -> None:
    _tmp(lay, token).unlink(missing_ok=True)


def aufraeumen(lay: paths.Layout, max_age_s: int = 86400) -> None:
    now = time.time()
    for p in lay.tmp.glob("import-*"):
        if now - p.stat().st_mtime > max_age_s:
            p.unlink(missing_ok=True)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decimal_guess(rows: list[list[str]], start: int) -> str:
    """Suggest the decimal mark from the data (shown preselected; the owner confirms)."""
    comma = dot = 0
    for r in rows[start + 1:start + 30]:
        for c in r:
            if re.fullmatch(r"-?\d{1,3}(\.\d{3})*,\d{2}", c.strip()):
                comma += 1
            elif re.fullmatch(r"-?\d+\.\d{2}", c.strip()):
                dot += 1
    return "," if comma >= dot else "."

