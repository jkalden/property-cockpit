"""An invented lease-desk database with the columns lease_desk/store.py creates (the subset the cockpit reads).

Used by the tests and by `cockpit demo`, which never reads a real lease-desk database. Everything in it is invented
and matches the sample family (samples/familie.yaml)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE documents (doc_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, filename TEXT NOT NULL,
    page_count INTEGER NOT NULL, text_source TEXT NOT NULL, doc_type TEXT, title TEXT, parent_doc_id TEXT,
    sequence_no INTEGER, signed_on TEXT, effective_from TEXT);
CREATE TABLE terms (doc_id TEXT NOT NULL, field TEXT NOT NULL, value_json TEXT, not_found INTEGER NOT NULL,
    status TEXT NOT NULL, reason TEXT NOT NULL, pages_json TEXT NOT NULL, quote TEXT NOT NULL,
    PRIMARY KEY (doc_id, field));
CREATE TABLE answers (doc_id TEXT NOT NULL, field TEXT NOT NULL, sha256 TEXT NOT NULL, kind TEXT NOT NULL,
    value_json TEXT, answered_at TEXT NOT NULL, PRIMARY KEY (doc_id, field));
"""


def term(con, doc, field, value, status="accepted", page=1, quote=None, reason=""):
    not_found = value is None
    con.execute("INSERT INTO terms VALUES (?,?,?,?,?,?,?,?)",
                (doc, field, json.dumps(value), int(not_found), "not_found" if not_found else status, reason,
                 json.dumps([] if not_found else [page]), "" if not_found else (quote or f"... {value} ...")))


def build(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.execute("INSERT INTO documents VALUES ('L01','aaa111','L01_mietvertrag.pdf',4,'text','lease',NULL,NULL,"
                "NULL,'2023-03-01','2023-04-01')")
    con.execute("INSERT INTO documents VALUES ('L02','bbb222','L02_nachtrag.pdf',1,'text','amendment',NULL,'L01',"
                "NULL,'2025-05-20','2025-07-01')")
    con.execute("INSERT INTO documents VALUES ('L03','ccc333','L03_abrechnung.pdf',2,'text','utility_statement',"
                "NULL,'L01',NULL,NULL,NULL)")
    con.execute("INSERT INTO documents VALUES ('L04','ddd444','L04_mietvertrag_foto.pdf',3,'ocr_llm','lease',"
                "NULL,NULL,NULL,NULL,NULL)")
    t = lambda *a, **k: term(con, "L01", *a, **k)          # noqa: E731
    t("tenant", "Speichenwerk Fahrräder (erfunden)", quote="Mieter: Speichenwerk Fahrräder (erfunden)")
    t("landlord", "GbR Hafenkante 3 (erfunden)")
    t("object_address", "Hafenkante 3, 00101 Lindhagen")
    t("object_unit", "Halle vorn")
    t("term_start", "2023-04-01", quote="beginnt am 1. April 2023")
    t("term_end", "2028-03-31")
    t("rent_net_monthly", "1850.00", page=2, quote="Die Nettomiete beträgt 1.850,00 EUR monatlich")
    t("service_charge_advance", "320.00", status="review", reason="conflict", page=3)
    t("vat_applies", True, page=3, quote="zuzüglich der gesetzlichen Umsatzsteuer")
    t("rent_adjustment_type", "staffel", page=2)
    t("staffel_steps", [{"from": "2024-04-01", "amount": "1900.00"}, {"from": "2025-04-01", "amount": "1950.00"}],
      page=2, quote="erhöht sich die Nettomiete")
    term(con, "L02", "effective_from", "2025-07-01")
    term(con, "L02", "changes", [{"field": "rent_net_monthly", "value": "2010.00"},
                                 {"field": "term_end", "value": "2030-03-31"}], quote="ab dem 1. Juli 2025")
    term(con, "L04", "tenant", "Backstube Morgenrot (erfunden)", status="review", reason="ocr_source")
    term(con, "L04", "rent_net_monthly", "990.00", status="review", reason="ocr_source")
    # the owner corrected the end date in lease-desk's clarify step (for the current file version)
    con.execute("INSERT INTO answers VALUES ('L01','term_end','aaa111','corrected','\"2028-04-30\"','2026-12-01')")
    # an answer for an older file version must not apply
    con.execute("INSERT INTO answers VALUES ('L01','landlord','old-sha','corrected','\"Jemand anders\"','2026-01-01')")
    con.commit()
    con.close()
    return path
