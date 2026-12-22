"""Master data: legal entities, holdings, properties, units, parties, accounts, matters and open questions.

Rules (PLAN.md section 2):

- An empty field is stored as NULL and shown as "unklar". Nothing is guessed; every row has a status
  "bestaetigt" or "unklar".
- Descriptive fields (name, address, notes) are changed in place; the audit log keeps the values before and after.
- Holdings (`beteiligung`) and the VAT option of a unit (`einheit_ust`) are time-dependent. They are never
  overwritten: a change closes the current row the day before the new one starts and adds a new row.
- Nothing is deleted. Rows are archived.

Who holds what, indirectly, is computed (`anteile`), never stored.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from . import audit
from . import db as DB

UNKLAR = "unklar"
STATUS = (("bestaetigt", "bestätigt"), ("unklar", "unklar"))


class Invalid(ValueError):
    """A form value was refused. `errors` maps field name to message."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


# ── field specs ────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"                # text, textarea, choice, date, decimal, ref
    required: bool = False
    choices: tuple = ()               # ((value, label), ...) for choice
    ref: str = ""                     # entity key for ref
    help: str = ""


@dataclass(frozen=True)
class Entity:
    key: str
    table: str
    label: str
    plural: str
    fields: tuple
    title: tuple = ("name",)          # columns that make the display name
    order: str = "id"
    sub: tuple = field(default_factory=tuple)


ART_RT = (("person", "Person"), ("gmbh", "GmbH"), ("gbr", "GbR"), ("gemeinschaft", "Bruchteilsgemeinschaft"),
          ("sonstige", "sonstige"), ("unklar", "unklar"))
ART_EINHEIT = (("wohnung", "Wohnung"), ("gewerbe", "Gewerbe"), ("buero", "Büro"), ("praxis", "Praxis"),
               ("laden", "Laden"), ("stellflaeche", "Stellfläche"), ("lager", "Lager"), ("sonstige", "sonstige"),
               ("unklar", "unklar"))
ART_PARTEI = (("mieter", "Mieter"), ("untermieter", "Untermieter"), ("handwerker", "Handwerker"),
              ("behoerde", "Behörde"), ("berater", "Berater"), ("bank", "Bank"), ("versorger", "Versorger"),
              ("sonstige", "sonstige"), ("unklar", "unklar"))
UST_ZEITRAUM = (("monat", "monatlich"), ("quartal", "vierteljährlich"), ("jahr", "jährlich"),
                ("keiner", "keine Voranmeldung"), ("unklar", "unklar"))
JA_NEIN = (("ja", "ja"), ("nein", "nein"), ("unklar", "unklar"))
VERSTEUERUNG = (("soll", "Soll (nach vereinbarten Entgelten)"), ("ist", "Ist (nach vereinnahmten Entgelten)"),
                ("unklar", "unklar"))
ZUGRIFF = (("fints", "FinTS (automatisch)"), ("csv", "CSV-Import"), ("manuell", "Ja/Nein-Abfrage"),
           ("unklar", "unklar"))
VORGANG_STATUS = (("offen", "offen"), ("abgeschlossen", "abgeschlossen"))
AUFGABE_STATUS = (("offen", "offen"), ("erledigt", "erledigt"), ("verworfen", "verworfen"))
LAENDER = (("HH", "Hamburg"), ("NI", "Niedersachsen"), ("SH", "Schleswig-Holstein"), ("unklar", "unklar"))

ENTITIES: dict[str, Entity] = {e.key: e for e in (
    Entity("rechtstraeger", "rechtstraeger", "Rechtsträger", "Rechtsträger", (
        Field("kuerzel", "Kürzel", required=True, help="kurz und eindeutig, z. B. für Auswahllisten"),
        Field("name", "Name", required=True),
        Field("art", "Art", "choice", required=True, choices=ART_RT),
        Field("status", "Status", "choice", required=True, choices=STATUS),
        Field("notiz", "Notiz", "textarea"),
    ), title=("kuerzel", "name"), order="art <> 'person', kuerzel"),
    Entity("objekt", "objekt", "Objekt", "Objekte", (
        Field("kuerzel", "Kürzel", required=True),
        Field("name", "Name", required=True),
        Field("strasse", "Straße"), Field("plz", "PLZ"), Field("ort", "Ort"),
        Field("grundbuch", "Grundbuch", help="Amtsgericht, Blatt, Flurstück"),
        Field("status", "Status", "choice", required=True, choices=STATUS),
        Field("notiz", "Notiz", "textarea"),
    ), title=("kuerzel", "name"), order="kuerzel"),
    Entity("einheit", "einheit", "Einheit", "Einheiten", (
        Field("objekt_id", "Objekt", "ref", required=True, ref="objekt"),
        Field("kuerzel", "Kürzel", required=True),
        Field("bezeichnung", "Bezeichnung", required=True),
        Field("art", "Art", "choice", required=True, choices=ART_EINHEIT),
        Field("flaeche_m2", "Fläche (m²)", "decimal"),
        Field("status", "Status", "choice", required=True, choices=STATUS),
        Field("notiz", "Notiz", "textarea"),
    ), title=("kuerzel", "bezeichnung"), order="kuerzel"),
    Entity("steuerkonto", "steuerkonto", "Steuerkonto", "Steuerkonten", (
        Field("rechtstraeger_id", "Rechtsträger", "ref", required=True, ref="rechtstraeger"),
        Field("finanzamt", "Finanzamt"),
        Field("steuernummer", "Steuernummer"),
        Field("steuerarten", "Steuerarten", help="z. B. USt, Feststellung, KSt, GewSt, ESt; „Minijob“ für die Termine der Minijob-Zentrale"),
        Field("ust_zeitraum", "USt-Voranmeldung", "choice", required=True, choices=UST_ZEITRAUM),
        Field("dauerfrist", "Dauerfristverlängerung", "choice", required=True, choices=JA_NEIN),
        Field("versteuerung", "Versteuerung", "choice", required=True, choices=VERSTEUERUNG,
              help="Ist-Versteuerung nur, wenn das Finanzamt sie gestattet hat (§ 20 UStG); im Zweifel unklar lassen"),
        Field("land", "Land des Finanzamts", "choice", required=True, choices=LAENDER,
              help="bestimmt die Feiertage, an denen sich Fristen verschieben (§ 108 Abs. 3 AO)"),
        Field("status", "Status", "choice", required=True, choices=STATUS),
        Field("notiz", "Notiz", "textarea"),
    ), title=("finanzamt", "steuerarten"), order="rechtstraeger_id"),
    Entity("partei", "partei", "Partei", "Parteien", (
        Field("art", "Art", "choice", required=True, choices=ART_PARTEI),
        Field("name", "Name", required=True),
        Field("kontakt", "Kontakt", "textarea"),
        Field("absender", "Mail-Absender", help="Adressen oder Domains, durch Komma getrennt (für den Mail-Eingang)"),
        Field("notiz", "Notiz", "textarea"),
    ), order="art, name"),
    Entity("konto", "konto", "Konto", "Konten", (
        Field("inhaber_id", "Inhaber", "ref", required=True, ref="rechtstraeger"),
        Field("bezeichnung", "Bezeichnung", required=True),
        Field("bank", "Bank"),
        Field("iban", "IBAN"),
        Field("zugriff", "Abruf", "choice", required=True, choices=ZUGRIFF),
        Field("status", "Status", "choice", required=True, choices=STATUS),
        Field("notiz", "Notiz", "textarea"),
    ), title=("bezeichnung",), order="inhaber_id, bezeichnung"),
    Entity("vorgang", "vorgang", "Vorgang", "Vorgänge", (
        Field("titel", "Titel", required=True),
        Field("beschreibung", "Beschreibung", "textarea"),
        Field("rechtstraeger_id", "Rechtsträger", "ref", ref="rechtstraeger"),
        Field("objekt_id", "Objekt", "ref", ref="objekt"),
        Field("status", "Status", "choice", required=True, choices=VORGANG_STATUS),
    ), title=("titel",), order="status, titel"),
    Entity("aufgabe", "aufgabe", "Aufgabe", "Aufgaben", (
        Field("titel", "Titel", required=True),
        Field("faellig_am", "fällig am", "date"),
        Field("beschreibung", "Beschreibung", "textarea"),
        Field("rechtstraeger_id", "Rechtsträger", "ref", ref="rechtstraeger"),
        Field("objekt_id", "Objekt", "ref", ref="objekt"),
        Field("status", "Status", "choice", required=True, choices=AUFGABE_STATUS),
    ), title=("titel",), order="status <> 'offen', coalesce(faellig_am, '9999'), id"),
    Entity("termin", "termin", "Termin", "Termine", (
        Field("titel", "Titel", required=True),
        Field("datum", "Datum", "date", required=True),
        Field("uhrzeit", "Uhrzeit", help="z. B. 14:30"),
        Field("ort", "Ort"),
        Field("notiz", "Notiz", "textarea"),
    ), title=("datum", "titel"), order="datum, uhrzeit"),
    Entity("pruefpunkt", "pruefpunkt", "Prüfpunkt", "Prüfpunkte", (
        Field("kuerzel", "Kürzel"),
        Field("frage", "Frage", "textarea", required=True),
        Field("blockiert", "Blockiert"),
        Field("rechtstraeger_id", "Rechtsträger", "ref", ref="rechtstraeger"),
        Field("objekt_id", "Objekt", "ref", ref="objekt"),
        Field("antwort", "Antwort", "textarea"),
    ), title=("kuerzel", "frage"), order="erledigt_am IS NOT NULL, kuerzel, id"),
)}

SINGLE_STATUS_DEFAULTS = {"status": "unklar", "ust_zeitraum": "unklar", "dauerfrist": "unklar", "zugriff": "unklar",
                          "land": "unklar", "versteuerung": "unklar"}
STATUS_DEFAULT_BY_ENTITY = {"vorgang": "offen", "aufgabe": "offen"}


# ── parsing ────────────────────────────────────────────────────────────────────────────────────────────────────────

def parse_decimal(raw: str) -> Decimal:
    """German or English notation: "1.234,5" -> 1234.5, "12,5" -> 12.5, "12.5" -> 12.5. Refuses anything else."""
    s = raw.strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d+", s):
        s = s.replace(",", ".")
    elif not re.fullmatch(r"\d+(\.\d+)?", s):
        raise InvalidOperation(raw)
    return Decimal(s)


def parse_date(raw: str) -> str:
    """ISO (2026-12-31) or German (31.12.2026). Returns ISO."""
    s = raw.strip()
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s)
    if m:
        s = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return date.fromisoformat(s).isoformat()


def _ref_exists(con, entity_key: str, rid: int) -> bool:
    return con.execute(f"SELECT 1 FROM {ENTITIES[entity_key].table} WHERE id=?", (rid,)).fetchone() is not None


def clean(con, ent: Entity, form: dict, partial: bool = False) -> dict:
    """Validate raw form strings against the spec. Empty means NULL ("unklar"). Raises Invalid."""
    out: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for f in ent.fields:
        if partial and f.name not in form:
            continue
        raw = (form.get(f.name) or "").strip()
        if not raw:
            if f.required and f.name == "status" and ent.key in STATUS_DEFAULT_BY_ENTITY:
                out[f.name] = STATUS_DEFAULT_BY_ENTITY[ent.key]
            elif f.required and f.name in SINGLE_STATUS_DEFAULTS:
                out[f.name] = SINGLE_STATUS_DEFAULTS[f.name]
            elif f.required:
                errors[f.name] = "Pflichtfeld"
            else:
                out[f.name] = None
            continue
        try:
            if f.kind == "choice":
                if raw not in {v for v, _ in f.choices}:
                    raise ValueError("unbekannter Wert")
                out[f.name] = raw
            elif f.kind == "decimal":
                v = parse_decimal(raw)
                if v < 0:
                    raise ValueError("darf nicht negativ sein")
                out[f.name] = str(v)
            elif f.kind == "date":
                out[f.name] = parse_date(raw)
            elif f.kind == "ref":
                rid = int(raw)
                if not _ref_exists(con, f.ref, rid):
                    raise ValueError("unbekannter Verweis")
                out[f.name] = rid
            else:
                out[f.name] = raw
        except (ValueError, InvalidOperation) as e:
            errors[f.name] = str(e) if isinstance(e, ValueError) and str(e) and not str(e).startswith(
                ("invalid", "Invalid")) else "ungültiger Wert"
    if errors:
        raise Invalid(errors)
    return out


# ── generic create / update / archive ──────────────────────────────────────────────────────────────────────────────

def get(con, ent: Entity, rid: int) -> Optional[dict]:
    r = con.execute(f"SELECT * FROM {ent.table} WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def rows(con, ent: Entity, archived: bool = False, where: str = "", args: tuple = ()) -> list[dict]:
    cond = [] if archived else ["archiviert_am IS NULL"]
    if where:
        cond.append(where)
    sql = f"SELECT * FROM {ent.table}" + (f" WHERE {' AND '.join(cond)}" if cond else "") + f" ORDER BY {ent.order}"
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def display(ent: Entity, row: dict) -> str:
    parts = [str(row[c]) for c in ent.title if row.get(c)]
    return " · ".join(parts) if parts else f"{ent.label} {row['id']}"


def _unique_error(e: Exception, ent: Entity) -> Optional[Invalid]:
    msg = str(e)
    if "UNIQUE" in msg:
        col = msg.rsplit(".", 1)[-1]
        return Invalid({col: "schon vergeben"})
    return None


def create(con, key: str, form: dict, actor: str = audit.OWNER) -> int:
    ent = ENTITIES[key]
    vals = clean(con, ent, form)
    now = DB.now_utc()
    vals.update(created_at=now, updated_at=now)
    cols = ", ".join(vals)
    try:
        with DB.tx(con):
            rid = con.execute(f"INSERT INTO {ent.table}({cols}) VALUES ({', '.join('?' * len(vals))})",
                              tuple(vals.values())).lastrowid
            audit.log(con, "anlegen", actor=actor, tbl=ent.table, row_id=rid, after=_public(vals))
    except Exception as e:
        err = _unique_error(e, ent)
        if err:
            raise err from e
        raise
    return rid


def update(con, key: str, rid: int, form: dict, actor: str = audit.OWNER) -> dict:
    """Change the fields present in `form`. Returns the changed fields {name: (before, after)}."""
    ent = ENTITIES[key]
    before = get(con, ent, rid)
    if before is None:
        raise KeyError(rid)
    vals = clean(con, ent, form, partial=True)
    changed = {k: (before[k], v) for k, v in vals.items() if before[k] != v}
    if not changed:
        return {}
    sets = ", ".join(f"{k}=?" for k in changed) + ", updated_at=?"
    try:
        with DB.tx(con):
            con.execute(f"UPDATE {ent.table} SET {sets} WHERE id=?",
                        (*[v for _, v in changed.values()], DB.now_utc(), rid))
            audit.log(con, "aendern", actor=actor, tbl=ent.table, row_id=rid,
                      before=_public({k: b for k, (b, _) in changed.items()}),
                      after=_public({k: a for k, (_, a) in changed.items()}))
    except Exception as e:
        err = _unique_error(e, ent)
        if err:
            raise err from e
        raise
    return changed


def archive(con, key: str, rid: int, actor: str = audit.OWNER) -> None:
    ent = ENTITIES[key]
    with DB.tx(con):
        n = con.execute(f"UPDATE {ent.table} SET archiviert_am=?, updated_at=? WHERE id=? AND archiviert_am IS NULL",
                        (DB.now_utc(), DB.now_utc(), rid)).rowcount
        if n:
            audit.log(con, "archivieren", actor=actor, tbl=ent.table, row_id=rid)


def _public(vals: dict) -> dict:
    """What goes into the audit log: every field except the timestamps, IBANs shortened."""
    out = {k: v for k, v in vals.items() if k not in ("created_at", "updated_at")}
    if out.get("iban"):
        out["iban"] = short_iban(out["iban"])
    return out


def short_iban(iban: Optional[str]) -> str:
    if not iban:
        return ""
    s = iban.replace(" ", "")
    return f"{s[:4]} … {s[-4:]}" if len(s) > 8 else "…"


def answer(con, rid: int, antwort: str, actor: str = audit.OWNER) -> None:
    """Answer an open question; the answer and its date are kept."""
    if not antwort.strip():
        raise Invalid({"antwort": "Pflichtfeld"})
    with DB.tx(con):
        con.execute("UPDATE pruefpunkt SET antwort=?, erledigt_am=?, updated_at=? WHERE id=?",
                    (antwort.strip(), date.today().isoformat(), DB.now_utc(), rid))
        audit.log(con, "beantworten", actor=actor, tbl="pruefpunkt", row_id=rid)


def reopen(con, rid: int, actor: str = audit.OWNER) -> None:
    with DB.tx(con):
        con.execute("UPDATE pruefpunkt SET erledigt_am=NULL, updated_at=? WHERE id=?", (DB.now_utc(), rid))
        audit.log(con, "wieder_oeffnen", actor=actor, tbl="pruefpunkt", row_id=rid)


# ── holdings: valid from / to, never overwritten ───────────────────────────────────────────────────────────────────

def _quote(raw: str) -> Optional[str]:
    raw = (raw or "").strip().rstrip("%").strip()
    if not raw:
        return None
    try:
        q = parse_decimal(raw)
    except InvalidOperation:
        raise Invalid({"quote": "keine Zahl"})
    if not (Decimal(0) < q <= Decimal(100)):
        raise Invalid({"quote": "muss größer als 0 und höchstens 100 sein"})
    return format(q.normalize(), "f")                      # "100", never "1E+2"; "12.5", not "12.50"


def _opt_date(raw: Optional[str], name: str) -> Optional[str]:
    if not raw or not raw.strip():
        return None
    try:
        return parse_date(raw)
    except ValueError:
        raise Invalid({name: "kein gültiges Datum"})


def parse_ziel(raw: str) -> tuple[Optional[int], Optional[int]]:
    """"rt:3" -> (3, None), "obj:2" -> (None, 2)."""
    m = re.fullmatch(r"(rt|obj):(\d+)", (raw or "").strip())
    if not m:
        raise Invalid({"ziel": "Pflichtfeld"})
    return (int(m.group(2)), None) if m.group(1) == "rt" else (None, int(m.group(2)))


def add_beteiligung(con, halter_id: int, ziel: str, quote: str, gueltig_von: str = "", quelle: str = "",
                    status: str = UNKLAR, actor: str = audit.OWNER) -> int:
    rt, obj = parse_ziel(ziel)
    errors = {}
    if not _ref_exists(con, "rechtstraeger", int(halter_id)):
        errors["halter_id"] = "unbekannt"
    if rt is not None and not _ref_exists(con, "rechtstraeger", rt):
        errors["ziel"] = "unbekannt"
    if obj is not None and not _ref_exists(con, "objekt", obj):
        errors["ziel"] = "unbekannt"
    if rt is not None and rt == int(halter_id):
        errors["ziel"] = "ein Rechtsträger kann nicht an sich selbst beteiligt sein"
    if status not in dict(STATUS):
        errors["status"] = "unbekannter Wert"
    if errors:
        raise Invalid(errors)
    q = _quote(quote)
    von = _opt_date(gueltig_von, "gueltig_von")
    if rt is not None and _creates_cycle(con, int(halter_id), rt):
        raise Invalid({"ziel": "das ergäbe eine Ringbeteiligung"})
    now = DB.now_utc()
    with DB.tx(con):
        rid = con.execute(
            "INSERT INTO beteiligung(halter_id, ziel_rt_id, ziel_objekt_id, quote, gueltig_von, quelle, status, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (int(halter_id), rt, obj, q, von, quelle.strip() or None, status, now, now)).lastrowid
        audit.log(con, "anlegen", actor=actor, tbl="beteiligung", row_id=rid,
                  after={"halter_id": int(halter_id), "ziel_rt_id": rt, "ziel_objekt_id": obj, "quote": q,
                         "gueltig_von": von, "status": status})
    return rid


def change_beteiligung(con, rid: int, quote: str, ab: str, quelle: str = "", status: str = UNKLAR,
                       actor: str = audit.OWNER) -> int:
    """A new share from `ab` on. The current row ends the day before and points at the new one."""
    old = con.execute("SELECT * FROM beteiligung WHERE id=?", (rid,)).fetchone()
    if old is None:
        raise KeyError(rid)
    if old["ersetzt_durch"] or old["gueltig_bis"]:
        raise Invalid({"ab": "diese Beteiligung ist schon beendet oder ersetzt"})
    start = _opt_date(ab, "ab")
    if not start:
        raise Invalid({"ab": "Pflichtfeld"})
    if old["gueltig_von"] and start <= old["gueltig_von"]:
        raise Invalid({"ab": "muss nach dem Beginn der bisherigen Beteiligung liegen"})
    q = _quote(quote)
    end = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    now = DB.now_utc()
    with DB.tx(con):
        new = con.execute(
            "INSERT INTO beteiligung(halter_id, ziel_rt_id, ziel_objekt_id, quote, gueltig_von, quelle, status, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (old["halter_id"], old["ziel_rt_id"], old["ziel_objekt_id"], q, start, quelle.strip() or None,
             status, now, now)).lastrowid
        con.execute("UPDATE beteiligung SET gueltig_bis=?, ersetzt_durch=?, updated_at=? WHERE id=?",
                    (end, new, now, rid))
        audit.log(con, "aendern_ab", actor=actor, tbl="beteiligung", row_id=rid,
                  before={"quote": old["quote"], "gueltig_bis": None},
                  after={"quote": q, "ab": start, "neue_id": new})
    return new


def end_beteiligung(con, rid: int, bis: str, actor: str = audit.OWNER) -> None:
    old = con.execute("SELECT * FROM beteiligung WHERE id=?", (rid,)).fetchone()
    if old is None:
        raise KeyError(rid)
    end = _opt_date(bis, "bis")
    if not end:
        raise Invalid({"bis": "Pflichtfeld"})
    if old["gueltig_von"] and end < old["gueltig_von"]:
        raise Invalid({"bis": "liegt vor dem Beginn"})
    if old["gueltig_bis"] or old["ersetzt_durch"]:
        raise Invalid({"bis": "diese Beteiligung ist schon beendet oder ersetzt"})
    with DB.tx(con):
        con.execute("UPDATE beteiligung SET gueltig_bis=?, updated_at=? WHERE id=?", (end, DB.now_utc(), rid))
        audit.log(con, "beenden", actor=actor, tbl="beteiligung", row_id=rid, after={"gueltig_bis": end})


def set_beteiligung_status(con, rid: int, status: str, quelle: str, actor: str = audit.OWNER) -> None:
    """Status and source may be corrected in place; share and dates may not."""
    if status not in dict(STATUS):
        raise Invalid({"status": "unbekannter Wert"})
    old = con.execute("SELECT status, quelle FROM beteiligung WHERE id=?", (rid,)).fetchone()
    with DB.tx(con):
        con.execute("UPDATE beteiligung SET status=?, quelle=?, updated_at=? WHERE id=?",
                    (status, quelle.strip() or None, DB.now_utc(), rid))
        audit.log(con, "aendern", actor=actor, tbl="beteiligung", row_id=rid, before=dict(old),
                  after={"status": status, "quelle": quelle.strip() or None})


def _creates_cycle(con, halter_id: int, ziel_rt_id: int) -> bool:
    """Would `halter` holding `ziel` close a ring? True if `ziel` already holds `halter`, directly or indirectly.
    (Holding the same target both directly and through a company, as is common, is not a ring.)"""
    seen, stack = set(), [halter_id]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for (h,) in con.execute("SELECT halter_id FROM beteiligung WHERE ziel_rt_id=? AND gueltig_bis IS NULL",
                                (cur,)).fetchall():
            if h == ziel_rt_id:
                return True
            stack.append(h)
    return False


def beteiligungen(con, *, halter_id: Optional[int] = None, ziel_rt_id: Optional[int] = None,
                  ziel_objekt_id: Optional[int] = None, history: bool = True) -> list[dict]:
    cond, args = [], []
    for col, v in (("b.halter_id", halter_id), ("b.ziel_rt_id", ziel_rt_id), ("b.ziel_objekt_id", ziel_objekt_id)):
        if v is not None:
            cond.append(f"{col}=?")
            args.append(v)
    if not history:
        cond.append("b.gueltig_bis IS NULL")
    sql = ("SELECT b.*, h.kuerzel AS halter_kuerzel, h.name AS halter_name, zr.kuerzel AS ziel_rt_kuerzel, "
           "zr.name AS ziel_rt_name, zo.kuerzel AS ziel_objekt_kuerzel, zo.name AS ziel_objekt_name "
           "FROM beteiligung b JOIN rechtstraeger h ON h.id=b.halter_id "
           "LEFT JOIN rechtstraeger zr ON zr.id=b.ziel_rt_id LEFT JOIN objekt zo ON zo.id=b.ziel_objekt_id")
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY coalesce(b.gueltig_bis, '9999') DESC, h.kuerzel, b.id"
    return [dict(r) for r in con.execute(sql, args).fetchall()]


# ── VAT option of a unit, valid from / to ──────────────────────────────────────────────────────────────────────────

def set_ust(con, einheit_id: int, option: str, ab: str = "", quelle: str = "", actor: str = audit.OWNER) -> int:
    if option not in dict(JA_NEIN):
        raise Invalid({"option": "unbekannter Wert"})
    start = _opt_date(ab, "ab")
    cur = con.execute("SELECT * FROM einheit_ust WHERE einheit_id=? AND gueltig_bis IS NULL AND ersetzt_durch IS NULL",
                      (einheit_id,)).fetchone()
    if cur is not None:
        if not start:
            raise Invalid({"ab": "für eine Änderung ist ein Datum nötig"})
        if cur["gueltig_von"] and start <= cur["gueltig_von"]:
            raise Invalid({"ab": "muss nach dem bisherigen Beginn liegen"})
    now = DB.now_utc()
    with DB.tx(con):
        new = con.execute("INSERT INTO einheit_ust(einheit_id, option, gueltig_von, quelle, created_at) "
                          "VALUES (?,?,?,?,?)", (einheit_id, option, start, quelle.strip() or None, now)).lastrowid
        if cur is not None:
            end = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
            con.execute("UPDATE einheit_ust SET gueltig_bis=?, ersetzt_durch=? WHERE id=?", (end, new, cur["id"]))
        audit.log(con, "ust_option", actor=actor, tbl="einheit", row_id=einheit_id,
                  before={"option": cur["option"]} if cur else None, after={"option": option, "ab": start})
    return new


def ust_history(con, einheit_id: int) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT * FROM einheit_ust WHERE einheit_id=? ORDER BY coalesce(gueltig_von, '0000') DESC, id DESC",
        (einheit_id,)).fetchall()]


def ust_am(con, einheit_id: int, tag: str) -> str:
    for r in ust_history(con, einheit_id):
        if _valid(r, tag):
            return r["option"]
    return UNKLAR


# ── computed: who holds what, directly and indirectly ──────────────────────────────────────────────────────────────

def _valid(row, tag: str) -> bool:
    return (row["gueltig_von"] is None or row["gueltig_von"] <= tag) and (row["gueltig_bis"] is None or tag <= row["gueltig_bis"])


@dataclass
class Anteil:
    halter_id: int
    halter: str
    art: str
    anteil: Optional[Decimal]          # share of the property in percent; None = unklar
    pfad: list[str]
    unklar_grund: str = ""


def anteile(con, tag: Optional[str] = None) -> dict[int, list[Anteil]]:
    """For each property: the end holders (persons, or entities whose holders are not recorded) with their
    share in percent, following holdings valid on `tag`. A share is None when any quote on its path is unknown."""
    tag = tag or date.today().isoformat()
    rts = {r["id"]: dict(r) for r in con.execute("SELECT id, kuerzel, name, art FROM rechtstraeger "
                                                 "WHERE archiviert_am IS NULL").fetchall()}
    holders_rt: dict[int, list] = {}
    holders_obj: dict[int, list] = {}
    for b in con.execute("SELECT * FROM beteiligung").fetchall():
        if not _valid(b, tag) or b["halter_id"] not in rts:
            continue
        q = Decimal(b["quote"]) if b["quote"] is not None else None
        target = holders_rt if b["ziel_rt_id"] is not None else holders_obj
        target.setdefault(b["ziel_rt_id"] or b["ziel_objekt_id"], []).append((b["halter_id"], q))

    out: dict[int, list[Anteil]] = {}
    for (oid,) in con.execute("SELECT id FROM objekt WHERE archiviert_am IS NULL ORDER BY kuerzel").fetchall():
        acc: dict[int, Anteil] = {}

        def walk(acc: dict, hid: int, factor: Optional[Decimal], path: list[str], grund: str) -> None:
            rt = rts[hid]
            here = path + [rt["kuerzel"]]
            if rt["art"] != "person" and hid in holders_rt and rt["kuerzel"] not in path:
                for hh, q in holders_rt[hid]:
                    nf = None if factor is None or q is None else factor * q / 100
                    walk(acc, hh, nf, here, grund or ("Quote unklar" if q is None else ""))
                return
            g = grund
            if rt["art"] != "person":
                g = g or "Gesellschafter nicht erfasst"
            prev = acc.get(hid)
            if prev is None:
                acc[hid] = Anteil(hid, rt["kuerzel"] + " · " + rt["name"], rt["art"], factor, [" → ".join(here)], g)
            else:
                prev.anteil = None if prev.anteil is None or factor is None else prev.anteil + factor
                prev.pfad.append(" → ".join(here))
                prev.unklar_grund = prev.unklar_grund or g

        for hid, q in holders_obj.get(oid, []):
            walk(acc, hid, q, [], "Quote unklar" if q is None else "")
        out[oid] = sorted(acc.values(), key=lambda a: (a.anteil is None, -(a.anteil or 0), a.halter))
    return out


# ── automatic hints for the review list ────────────────────────────────────────────────────────────────────────────

@dataclass
class Hinweis:
    text: str
    link: str
    schwere: str = "warn"              # warn, info


def hinweise(con, tag: Optional[str] = None) -> list[Hinweis]:
    tag = tag or date.today().isoformat()
    out: list[Hinweis] = []
    rts = [dict(r) for r in con.execute("SELECT * FROM rechtstraeger WHERE archiviert_am IS NULL ORDER BY kuerzel")]
    objs = [dict(r) for r in con.execute("SELECT * FROM objekt WHERE archiviert_am IS NULL ORDER BY kuerzel")]
    bets = [b for b in con.execute("SELECT * FROM beteiligung").fetchall() if _valid(b, tag)]

    def check_sum(rows, what: str, link: str) -> None:
        if not rows:
            return
        known = [Decimal(b["quote"]) for b in rows if b["quote"] is not None]
        unknown = len(rows) - len(known)
        total = sum(known, Decimal(0))
        if unknown:
            out.append(Hinweis(f"{what}: {unknown} Quote(n) unklar, bekannt sind {fmt_pct(total)}", link))
        elif total != 100:
            out.append(Hinweis(f"{what}: die Quoten ergeben {fmt_pct(total)} statt 100 %", link))

    for rt in rts:
        rows = [b for b in bets if b["ziel_rt_id"] == rt["id"]]
        link = f"/e/rechtstraeger/{rt['id']}"
        if rt["art"] in ("gmbh", "gbr", "gemeinschaft") and not rows:
            out.append(Hinweis(f"{rt['kuerzel']}: keine Gesellschafter erfasst", link))
        check_sum(rows, rt["kuerzel"], link)
        if rt["art"] != "person" and not con.execute(
                "SELECT 1 FROM steuerkonto WHERE rechtstraeger_id=? AND archiviert_am IS NULL", (rt["id"],)).fetchone():
            out.append(Hinweis(f"{rt['kuerzel']}: kein Steuerkonto erfasst", link))
        if rt["status"] == UNKLAR:
            out.append(Hinweis(f"{rt['kuerzel']}: Stammdaten noch nicht bestätigt", link, "info"))
    for o in objs:
        rows = [b for b in bets if b["ziel_objekt_id"] == o["id"]]
        link = f"/e/objekt/{o['id']}"
        if not rows:
            out.append(Hinweis(f"{o['kuerzel']}: kein Eigentümer erfasst", link))
        check_sum(rows, f"{o['kuerzel']} (Eigentum)", link)
        if not con.execute("SELECT 1 FROM einheit WHERE objekt_id=? AND archiviert_am IS NULL", (o["id"],)).fetchone():
            out.append(Hinweis(f"{o['kuerzel']}: keine Einheit erfasst", link))
        if o["status"] == UNKLAR:
            out.append(Hinweis(f"{o['kuerzel']}: Stammdaten noch nicht bestätigt", link, "info"))
    for e in con.execute("SELECT * FROM einheit WHERE archiviert_am IS NULL ORDER BY kuerzel").fetchall():
        if ust_am(con, e["id"], tag) == UNKLAR:
            out.append(Hinweis(f"{e['kuerzel']}: Umsatzsteuer-Option unklar", f"/e/einheit/{e['id']}"))
    for s in con.execute("SELECT s.*, r.kuerzel FROM steuerkonto s JOIN rechtstraeger r ON r.id=s.rechtstraeger_id "
                         "WHERE s.archiviert_am IS NULL").fetchall():
        if not s["steuernummer"]:
            out.append(Hinweis(f"{s['kuerzel']}: Steuernummer fehlt", f"/e/steuerkonto/{s['id']}"))
    return out


def fmt_pct(v: Optional[Decimal]) -> str:
    if v is None:
        return "unklar"
    q = v.quantize(Decimal("0.01"))
    s = f"{q:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if s.endswith(",00"):
        s = s[:-3]
    return f"{s} %"
