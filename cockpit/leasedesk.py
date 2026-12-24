"""Read-only access to a lease-desk database (github.com/jkalden/lease-desk).

lease-desk reads the lease PDFs and stores, per document, the extracted terms with a verbatim quote and page, plus
the owner's answers from its `clarify` step. The cockpit reads that file and NEVER writes it:

- the file is opened with SQLite's `mode=ro`, so any write fails inside SQLite;
- this module contains no INSERT, UPDATE, DELETE or DDL (tests/test_guards.py checks that);
- the schema is checked on every open; when lease-desk changes it, the cockpit refuses with the missing columns
  instead of reading wrong data.

The owner's answers override extracted values the same way lease-desk does (contracts.terms_of): an answer applies
only to the file version (SHA-256) it was given for. The path comes from `COCKPIT_LEASEDESK_DB`.

What the cockpit takes from here are PROPOSALS. Values lease-desk did not accept (status "review" or "not_found")
are shown with their reason but never filled into a form.
"""
from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

ENV = "COCKPIT_LEASEDESK_DB"

# The columns the cockpit relies on (lease_desk/store.py, SCHEMA). `answers` is optional: older databases lack it.
REQUIRED = {
    "documents": {"doc_id", "sha256", "filename", "doc_type", "parent_doc_id", "signed_on", "effective_from"},
    "terms": {"doc_id", "field", "value_json", "not_found", "status", "reason", "pages_json", "quote"},
}
OPTIONAL = {"answers": {"doc_id", "field", "sha256", "kind", "value_json"}}


class LeaseDeskError(RuntimeError):
    pass


@dataclass
class Term:
    value: Any
    not_found: bool
    status: str                 # accepted | review | not_found | info
    reason: str = ""
    pages: list = field(default_factory=list)
    quote: str = ""
    answer: str = ""            # the owner's answer in lease-desk: confirmed | corrected | absent | wrong

    @property
    def quote_supports_value(self) -> bool:
        """False when the owner corrected the value: the quote then shows what the model read, not the value."""
        return self.answer != "corrected"

    @property
    def usable(self) -> bool:
        """Only accepted values may be prefilled into a form."""
        return self.status == "accepted" and not self.not_found and self.value not in (None, "", [])


@dataclass
class Document:
    doc_id: str
    sha256: str
    filename: str
    doc_type: Optional[str]
    parent_doc_id: Optional[str]
    signed_on: Optional[str]
    effective_from: Optional[str]
    terms: dict[str, Term]
    amendments: list["Document"] = field(default_factory=list)

    def term(self, name: str) -> Term:
        return self.terms.get(name) or Term(None, True, "not_found")


def db_path() -> Optional[Path]:
    raw = os.environ.get(ENV)
    return Path(raw) if raw else None


def connect(path: Optional[Path] = None) -> sqlite3.Connection:
    path = path or db_path()
    if path is None:
        raise LeaseDeskError(f"{ENV} is not set; point it at the lease-desk database (lease-desk.db)")
    path = Path(path)
    if not path.is_file():
        raise LeaseDeskError(f"no lease-desk database at {path}")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    missing = check_schema(con)
    if missing:
        con.close()
        raise LeaseDeskError("the lease-desk database has a different schema; missing: " + ", ".join(missing))
    return con


def _columns(con, table: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}


def check_schema(con) -> list[str]:
    missing = []
    for table, cols in REQUIRED.items():
        have = _columns(con, table)
        if not have:
            missing.append(f"table {table}")
            continue
        missing += [f"{table}.{c}" for c in sorted(cols - have)]
    for table, cols in OPTIONAL.items():
        have = _columns(con, table)
        if have:
            missing += [f"{table}.{c}" for c in sorted(cols - have)]
    return missing


def _answers(con, doc_id: str) -> dict[str, dict]:
    if not _columns(con, "answers"):
        return {}
    rows = con.execute("SELECT a.field, a.kind, a.value_json FROM answers a JOIN documents d "
                       "ON d.doc_id = a.doc_id AND d.sha256 = a.sha256 WHERE a.doc_id = ?", (doc_id,))
    return {r[0]: {"kind": r[1], "value": json.loads(r[2]) if r[2] else None} for r in rows}


def terms_of(con, doc_id: str) -> dict[str, Term]:
    """The document's terms with the owner's answers applied, as lease-desk applies them."""
    terms: dict[str, Term] = {}
    for r in con.execute("SELECT field, value_json, not_found, status, reason, pages_json, quote FROM terms "
                         "WHERE doc_id = ?", (doc_id,)):
        try:
            value = json.loads(r[1]) if r[1] else None
            pages = json.loads(r[5]) if r[5] else []
        except json.JSONDecodeError:
            value, pages = None, []
        terms[r[0]] = Term(value, bool(r[2]), r[3], r[4] or "", pages, r[6] or "")
    for f, a in _answers(con, doc_id).items():
        t = terms.setdefault(f, Term(None, True, "not_found"))
        t.answer = a["kind"]
        if a["kind"] in ("confirmed", "corrected"):
            t.value, t.not_found, t.status, t.reason = a["value"], False, "accepted", "owner"
        elif a["kind"] == "absent":
            t.value, t.not_found, t.status, t.reason = None, True, "not_found", "owner"
        else:
            t.status, t.reason = "review", "owner_says_wrong"
    return terms


def documents(con) -> list[Document]:
    """Leases with their amendments; documents of other types are listed on their own."""
    docs = []
    for r in con.execute("SELECT doc_id, sha256, filename, doc_type, parent_doc_id, signed_on, effective_from "
                         "FROM documents ORDER BY doc_id"):
        docs.append(Document(r[0], r[1], r[2], r[3], r[4], r[5], r[6], terms_of(con, r[0])))
    by_id = {d.doc_id: d for d in docs}
    top = []
    for d in docs:
        parent = by_id.get(d.parent_doc_id or "")
        if d.doc_type == "amendment" and parent is not None:
            parent.amendments.append(d)
        else:
            top.append(d)
    for d in top:
        d.amendments.sort(key=lambda a: (a.term("effective_from").value or a.effective_from or "", a.doc_id))
    return top


def document(con, doc_id: str) -> Optional[Document]:
    for d in documents(con):
        if d.doc_id == doc_id:
            return d
    return None


# ── value conversion: only well-formed values become proposals ─────────────────────────────────────────────────────

def euro_to_cent(value: Any) -> Optional[int]:
    """"4686.00" or "4.686,00" -> 468600. Anything else -> None (then the owner types it)."""
    if value is None:
        return None
    s = str(value).strip().replace("€", "").replace("EUR", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    if d < 0 or d != d.quantize(Decimal("0.01")):
        return None
    return int(d * 100)


def iso_date(value: Any) -> Optional[str]:
    from datetime import date
    try:
        return date.fromisoformat(str(value).strip()).isoformat() if value else None
    except ValueError:
        return None


ANPASSUNG = {"staffel": "staffel", "index": "index", "none": "keine"}


@dataclass
class Vorschlag:
    """One field the cockpit can take over, with where it comes from."""
    feld: str
    label: str
    wert: Any                  # converted, ready for the form; None when not usable
    roh: Any                   # what lease-desk holds
    term: Term
    doc_id: str

    @property
    def usable(self) -> bool:
        return self.term.usable and self.wert is not None


FIELDS = (
    ("tenant", "mieter", "Mieter", lambda v: str(v).strip() or None),
    ("landlord", "vermieter", "Vermieter", lambda v: str(v).strip() or None),
    ("object_address", "anschrift", "Anschrift laut Vertrag", lambda v: str(v).strip() or None),
    ("object_unit", "einheit", "Einheit laut Vertrag", lambda v: str(v).strip() or None),
    ("area_sqm", "flaeche", "Fläche (m²)", lambda v: str(v).strip() or None),
    ("term_start", "beginn", "Beginn", iso_date),
    ("term_end", "ende", "Ende der festen Laufzeit", iso_date),
    ("rent_net_monthly", "nettomiete_cent", "Nettomiete monatlich", euro_to_cent),
    ("service_charge_advance", "nebenkosten_cent", "Nebenkosten-Vorauszahlung monatlich", euro_to_cent),
    ("vat_applies", "ust", "Umsatzsteuer", lambda v: {True: "ja", False: "nein"}.get(v)),
    ("rent_adjustment_type", "anpassung", "Mietanpassung", lambda v: ANPASSUNG.get(str(v))),
)


def vorschlaege(doc: Document) -> list[Vorschlag]:
    out = []
    for ld_field, feld, label, conv in FIELDS:
        t = doc.term(ld_field)
        try:
            wert = conv(t.value) if t.value is not None and not t.not_found else None
        except Exception:
            wert = None
        out.append(Vorschlag(feld, label, wert, t.value, t, doc.doc_id))
    return out


@dataclass
class Stufe:
    """A future rent from a date on: a staffel step of the lease, or a change made by an amendment."""
    ab: Optional[str]
    nettomiete_cent: Optional[int]
    nebenkosten_cent: Optional[int]
    herkunft: str              # "Staffel D01" / "Nachtrag D03"
    doc_id: str
    term: Term

    @property
    def usable(self) -> bool:
        return self.term.usable and self.ab is not None and (
            self.nettomiete_cent is not None or self.nebenkosten_cent is not None)


def stufen(doc: Document) -> list[Stufe]:
    """Staffel steps and amendment rents by date. An accepted amendment change {"field": "staffel_steps", "value": []}
    cancels the steps after its date, as in lease-desk's contract_state; on that date itself its own rent wins."""
    out = []
    st = doc.term("staffel_steps")
    if isinstance(st.value, list) and not st.not_found:
        for step in st.value:
            if isinstance(step, dict):
                out.append(Stufe(iso_date(step.get("from")), euro_to_cent(step.get("amount")), None,
                                 f"Staffel {doc.doc_id}", doc.doc_id, st))
    for a in doc.amendments:
        ch = a.term("changes")
        ab = iso_date(a.term("effective_from").value or a.effective_from)
        if not isinstance(ch.value, list) or ch.not_found:
            continue
        aufgehoben = ab and ch.usable and any(isinstance(c, dict) and c.get("field") == "staffel_steps"
                                              and c.get("value") == [] for c in ch.value)
        rent = next((euro_to_cent(c.get("value")) for c in ch.value
                     if isinstance(c, dict) and c.get("field") == "rent_net_monthly"), None)
        nk = next((euro_to_cent(c.get("value")) for c in ch.value
                   if isinstance(c, dict) and c.get("field") == "service_charge_advance"), None)
        if aufgehoben:
            out = [s for s in out if s.doc_id != doc.doc_id or not s.ab or s.ab < ab
                   or (s.ab == ab and rent is None)]
        if rent is not None or nk is not None:
            out.append(Stufe(ab, rent, nk, f"Nachtrag {a.doc_id}", a.doc_id, ch))
    return sorted(out, key=lambda s: s.ab or "")


def other_changes(doc: Document) -> list[tuple[str, str, Any]]:
    """Amendment changes the cockpit does not turn into terms (end date, unit, area ...), for the owner to read."""
    out = []
    for a in doc.amendments:
        ch = a.term("changes")
        if isinstance(ch.value, list):
            for c in ch.value:
                if isinstance(c, dict) and c.get("field") not in ("rent_net_monthly", "service_charge_advance"):
                    out.append((a.doc_id, str(c.get("field")), c.get("value")))
    return out
