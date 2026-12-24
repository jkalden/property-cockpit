"""Leases: lease-desk read-only, proposals only from accepted values, dated terms, review hints, pages."""
from __future__ import annotations

import json
import sqlite3

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth
from cockpit import db as DB
from cockpit import leasedesk as LD
from cockpit import stammdaten as S
from cockpit import vertraege as V
from cockpit.app import create_app
from cockpit.samples import leasedesk_demo, load_into


@pytest.fixture
def ld(tmp_path, monkeypatch):
    p = leasedesk_demo.build(tmp_path / "lease-desk.db")
    monkeypatch.setenv(LD.ENV, str(p))
    return p


class _Con:
    """The connection plus the demo family's ids (a sqlite3 connection takes no extra attributes)."""

    def __init__(self, c, ids):
        self._c, self.ids = c, ids

    def __getattr__(self, name):
        return getattr(self._c, name)


@pytest.fixture
def con(demo):
    with DB.session(demo) as c:
        yield _Con(c, load_into(c, demo))


# ── lease-desk reader ──────────────────────────────────────────────────────────────────────────────────────────────

def test_reader_is_read_only(ld):
    c = LD.connect()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        c.execute("DELETE FROM terms")
    c.close()


def test_schema_change_is_refused(ld):
    c = sqlite3.connect(ld)
    c.execute("ALTER TABLE terms RENAME COLUMN quote TO zitat")
    c.commit()
    c.close()
    with pytest.raises(LD.LeaseDeskError, match="terms.quote"):
        LD.connect()


def test_missing_config_and_file(monkeypatch, tmp_path):
    monkeypatch.delenv(LD.ENV, raising=False)
    with pytest.raises(LD.LeaseDeskError, match="not set"):
        LD.connect()
    with pytest.raises(LD.LeaseDeskError, match="no lease-desk database"):
        LD.connect(tmp_path / "nope.db")


def test_documents_and_answers(ld):
    c = LD.connect()
    docs = {d.doc_id: d for d in LD.documents(c)}
    c.close()
    assert set(docs) == {"L01", "L03", "L04"}                  # the amendment hangs below its lease
    l01 = docs["L01"]
    assert [a.doc_id for a in l01.amendments] == ["L02"]
    assert l01.term("term_end").value == "2028-04-30" and l01.term("term_end").reason == "owner"
    assert l01.term("landlord").value == "GbR Hafenkante 3 (erfunden)"     # answer for an old file ignored


def test_only_accepted_values_are_usable(ld):
    c = LD.connect()
    l01 = LD.document(c, "L01")
    l04 = LD.document(c, "L04")
    c.close()
    p = {v.feld: v for v in LD.vorschlaege(l01)}
    assert p["nettomiete_cent"].usable and p["nettomiete_cent"].wert == 185000
    assert not p["nebenkosten_cent"].usable                    # status review
    assert p["ust"].wert == "ja" and p["anpassung"].wert == "staffel" and p["beginn"].wert == "2023-04-01"
    assert not any(v.usable for v in LD.vorschlaege(l04))      # values from a photo: always review


def test_steps_from_staffel_and_amendment(ld):
    c = LD.connect()
    l01 = LD.document(c, "L01")
    c.close()
    st = LD.stufen(l01)
    assert [(s.ab, s.nettomiete_cent, s.herkunft) for s in st] == [
        ("2024-04-01", 190000, "Staffel L01"), ("2025-04-01", 195000, "Staffel L01"),
        ("2025-07-01", 201000, "Nachtrag L02")]
    assert LD.other_changes(l01) == [("L02", "term_end", "2030-03-31")]


def _nachtrag(ld, changes, status="accepted"):
    c = sqlite3.connect(ld)
    c.execute("UPDATE terms SET value_json=?, status=? WHERE doc_id='L02' AND field='changes'",
              (json.dumps(changes), status))
    c.commit()
    c.close()
    c = LD.connect()
    try:
        return [(s.ab, s.nettomiete_cent) for s in LD.stufen(LD.document(c, "L01"))]
    finally:
        c.close()


AUFGEHOBEN = {"field": "staffel_steps", "value": []}


def test_an_amendment_that_cancels_the_staffel_removes_its_later_steps(ld):
    c = sqlite3.connect(ld)
    c.execute("UPDATE terms SET value_json='\"2024-09-01\"' WHERE doc_id='L02' AND field='effective_from'")
    c.commit()
    c.close()
    miete = {"field": "rent_net_monthly", "value": "2010.00"}
    assert _nachtrag(ld, [AUFGEHOBEN]) == [("2024-04-01", 190000)]
    assert _nachtrag(ld, [AUFGEHOBEN, miete]) == [("2024-04-01", 190000), ("2024-09-01", 201000)]
    # lease-desk is unsure about the amendment: nothing is dropped on its word
    assert len(_nachtrag(ld, [AUFGEHOBEN], status="review")) == 2


def test_on_the_day_of_the_cancellation_the_amendment_rent_wins(ld):
    c = sqlite3.connect(ld)
    c.execute("UPDATE terms SET value_json='\"2025-04-01\"' WHERE doc_id='L02' AND field='effective_from'")
    c.commit()
    c.close()
    assert _nachtrag(ld, [AUFGEHOBEN, {"field": "rent_net_monthly", "value": "2010.00"}]) == [
        ("2024-04-01", 190000), ("2025-04-01", 201000)]
    assert _nachtrag(ld, [AUFGEHOBEN]) == [("2024-04-01", 190000), ("2025-04-01", 195000)]   # as lease-desk does


@pytest.mark.parametrize("raw,c", [("1850.00", 185000), ("1.850,00", 185000), ("1850", 185000), ("12.345", None),
                                   ("abc", None), (None, None), ("-5", None)])
def test_euro_to_cent(raw, c):
    assert LD.euro_to_cent(raw) == c


# ── dated terms ────────────────────────────────────────────────────────────────────────────────────────────────────

def _lease(con, **kw):
    f = {"kuerzel": "M-1", "mieter_id": "1", "vermieter_id": str(con.ids["GBR-HK"]), "beginn": "2023-04-01",
         "art": "schriftlich", "status": "unklar", **kw}
    return V.create(con, f, ["1"], bedingung={"nettomiete": "1.850,00", "nebenkosten": "320", "ust": "ja",
                                                "faellig_tag": "3", "anpassung": "staffel"})


def test_terms_follow_the_date(con):
    vid = _lease(con)
    V.add_bedingung(con, vid, {"gueltig_ab": "2024-04-01", "nettomiete": "1900", "nebenkosten": "320", "ust": "ja"})
    assert V.bedingung_am(con, vid, "2024-03-31")["nettomiete_cent"] == 185000
    assert V.bedingung_am(con, vid, "2024-04-01")["nettomiete_cent"] == 190000
    assert V.bedingung_am(con, vid, "2023-01-01") is None


def test_same_day_twice_needs_a_cancellation(con):
    vid = _lease(con)
    with pytest.raises(S.Invalid, match="stornieren"):
        V.add_bedingung(con, vid, {"gueltig_ab": "2023-04-01", "nettomiete": "1"})
    bid = V.bedingung_am(con, vid, "2023-05-01")["id"]
    with pytest.raises(S.Invalid):
        V.storno_bedingung(con, bid, " ")                      # a reason is required
    V.storno_bedingung(con, bid, "Tippfehler")
    V.add_bedingung(con, vid, {"gueltig_ab": "2023-04-01", "nettomiete": "1850,50"})
    assert V.bedingung_am(con, vid, "2023-05-01")["nettomiete_cent"] == 185050
    rows = V.bedingungen(con, vid)
    assert any(r["storno_grund"] == "Tippfehler" for r in rows)  # the cancelled row stays


@pytest.mark.parametrize("raw", ["12,345", "zwölf", "-3"])
def test_money_input_is_checked(con, raw):
    vid = _lease(con)
    with pytest.raises(S.Invalid):
        V.add_bedingung(con, vid, {"gueltig_ab": "2026-01-01", "nettomiete": raw})


def test_oral_tenancy_and_hints(con):
    vid = V.create(con, {"kuerzel": "ORAL", "mieter_neu": "Mieter ohne Vertrag (erfunden)", "art": "ohne_vertrag",
                         "beginn": "2026-01-01"}, ["2"], bedingung={"nettomiete": ""})
    texts = [h.text for h in V.hinweise(con, "2026-06-01")]
    assert "ORAL: Mietverhältnis ohne schriftlichen Vertrag" in texts
    assert "ORAL: aktuelle Nettomiete unklar" in texts
    assert V.get(con, vid)["mieter_id"]                         # the new tenant became a party
    assert any("kein laufender Mietvertrag" in t for t in texts)


def test_a_failed_lease_leaves_no_half_written_tenant(con):
    _lease(con)
    before = con.execute("SELECT count(*) FROM partei").fetchone()[0]
    with pytest.raises(S.Invalid, match="kuerzel"):
        V.create(con, {"kuerzel": "M-1", "mieter_neu": "Neuer Mieter (erfunden)"}, [])   # duplicate short name
    assert con.execute("SELECT count(*) FROM partei").fetchone()[0] == before
    assert not con.in_transaction


def test_update_changes_only_the_fields_it_is_given(con):
    vid = _lease(con, ende="2028-03-31", notiz="Schlüssel beim Hausmeister")
    alt = V.get(con, vid)
    assert V.update(con, vid, {"notiz": "neu"}) == {"notiz": ("Schlüssel beim Hausmeister", "neu")}
    assert V.update(con, vid, {"ende": ""}) == {"ende": ("2028-03-31", None)}      # sent empty: cleared
    neu = V.get(con, vid)
    assert {k for k in alt if alt[k] != neu[k]} <= {"notiz", "ende", "updated_at"}
    V.update(con, vid, {"mieter_neu": "Nachmieter (erfunden)"})                    # a new tenant replaces the old one
    assert V.get(con, vid)["mieter_id"] not in (None, alt["mieter_id"])
    with pytest.raises(S.Invalid, match="liegt vor dem Beginn"):
        V.update(con, vid, {"ende": "2020-01-01"})                                 # checked against the stored start


def test_end_before_start_is_refused(con):
    with pytest.raises(S.Invalid) as e:
        V.create(con, {"kuerzel": "X", "beginn": "2026-01-01", "ende": "2025-01-01"}, [])
    assert "ende" in e.value.errors


def test_changed_file_is_flagged(con, ld):
    c = LD.connect()
    doc = LD.document(c, "L01")
    c.close()
    V.import_lease(con, doc, {"kuerzel": "L01", "beginn": "2023-04-01", "nettomiete": "1.850,00", "ust": "ja",
                              "anpassung": "staffel", "art": "schriftlich"}, ["1"], [])
    assert not [h for h in V.hinweise(con, ld_shas={"L01": "aaa111"}) if "geändert" in h.text]
    assert [h for h in V.hinweise(con, ld_shas={"L01": "zzz999"}) if "geändert" in h.text]


# ── taking over from lease-desk ────────────────────────────────────────────────────────────────────────────────────

def test_import_keeps_quotes_only_for_unchanged_values(con, ld):
    c = LD.connect()
    doc = LD.document(c, "L01")
    c.close()
    vid = V.import_lease(con, doc, {"kuerzel": "L01", "mieter_neu": "Speichenwerk Fahrräder (erfunden)",
                                    "vermieter_id": str(con.ids["GBR-HK"]), "beginn": "2023-04-01",
                                    "ende": "2028-04-30", "nettomiete": "1.850,00", "nebenkosten": "330,00",
                                    "ust": "ja", "anpassung": "staffel", "art": "schriftlich", "status": "unklar"},
                         ["1", "2"], ["0", "1", "2"])
    belege = {b["feld"]: b for b in V.belege(con, vid)}
    assert belege["nettomiete_cent"]["zitat"] == "Die Nettomiete beträgt 1.850,00 EUR monatlich"
    assert belege["nettomiete_cent"]["ld_sha256"] == "aaa111" and belege["nettomiete_cent"]["seiten"] == "2"
    assert "nebenkosten_cent" not in belege                     # typed by the owner, lease-desk was unsure
    # the end date is the owner's correction in lease-desk: the model's quote ("2028-03-31") must not stand as proof
    assert belege["ende"]["wert"] == "2028-04-30" and belege["ende"]["zitat"] == ""
    assert belege["ende"]["ld_status"] == "owner_corrected"
    assert {b["feld"]: b["anzeige"] for b in V.belege(con, vid)}["nettomiete_cent"] == "1.850,00 €"
    assert [b["nettomiete_cent"] for b in V.bedingungen(con, vid)] == [201000, 195000, 190000, 185000]
    assert V.bedingung_am(con, vid, "2025-08-01")["quelle"] == "lease-desk Nachtrag L02"
    with pytest.raises(S.Invalid, match="schon übernommen"):
        V.import_lease(con, doc, {"kuerzel": "L01b"}, [], [])


def test_import_refuses_an_unsure_step(con, ld, tmp_path):
    c = sqlite3.connect(ld)
    c.execute("UPDATE terms SET status='review' WHERE doc_id='L02' AND field='changes'")
    c.commit()
    c.close()
    c = LD.connect()
    doc = LD.document(c, "L01")
    c.close()
    with pytest.raises(S.Invalid):
        V.import_lease(con, doc, {"kuerzel": "L01", "beginn": "2023-04-01"}, [], ["2"])


# ── pages ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(demo, ld):
    with DB.session(demo) as c:
        load_into(c, demo)
    auth.set_passphrase(demo, PASS)
    cl = TestClient(create_app())
    cl.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    return cl


def post(c, url, data):
    return c.post(url, data=data, headers=ORIGIN, follow_redirects=False)


def test_import_page_prefills_only_accepted_values(client):
    t = client.get("/vertraege/lease-desk/L01").text
    assert 'name="nettomiete" type="text" inputmode="decimal" value="1850,00"' in t
    assert 'name="nebenkosten" type="text" inputmode="decimal" value=""' in t
    assert "lease-desk unsicher" in t and "Die Nettomiete beträgt 1.850,00 EUR monatlich" in t
    assert 'selected>Speichenwerk Fahrräder (erfunden)</option>' in t     # the known tenant is recognised
    assert "2028-04-30 (deine Korrektur in lease-desk)" in t and "ursprünglich gelesenen Wert" in t


def test_import_page_escapes_document_text(client, ld):
    c = sqlite3.connect(ld)
    c.execute("UPDATE terms SET quote='<script>alert(1)</script>' WHERE doc_id='L01' AND field='rent_net_monthly'")
    c.commit()
    c.close()
    t = client.get("/vertraege/lease-desk/L01").text
    assert "<script>" not in t and "&lt;script&gt;" in t


def test_full_import_through_the_page(client):
    r = client.post("/vertraege/lease-desk/L01", headers=ORIGIN, follow_redirects=False, data={
        "kuerzel": "L01", "mieter_neu": "Speichenwerk Fahrräder (erfunden)", "beginn": "2023-04-01",
        "nettomiete": "1850,00", "ust": "ja", "anpassung": "staffel", "art": "schriftlich", "status": "unklar",
        "einheiten": ["1"], "stufen": ["0", "1"]})
    assert r.status_code == 303
    t = client.get(r.headers["location"]).text
    assert "1.950,00 €" in t and "Herkunft der Werte" in t
    assert "übernommen als L01" in client.get("/vertraege/lease-desk").text
    assert client.get("/vertraege/lease-desk/L01", follow_redirects=False).status_code == 303


def test_lease_pages(client):
    r = post(client, "/vertraege/neu", {"kuerzel": "HK-M2", "mieter_id": "2", "beginn": "2024-01-01",
                                        "art": "schriftlich", "nettomiete": "2.400,00", "ust": "ja",
                                        "einheiten": "2"})
    assert r.status_code == 303
    url = r.headers["location"]
    assert "2.400,00 €" in client.get(url).text
    assert post(client, url + "/bedingung", {"gueltig_ab": "2026-01-01", "nettomiete": "2500"}).status_code == 303
    assert "2.500,00 €" in client.get("/vertraege").text
    assert post(client, url + "/einheiten", {"einheiten": ["2", "3"]}).status_code == 303
    assert post(client, url, {"kuerzel": "HK-M2", "art": "ohne_vertrag", "status": "unklar",
                              "beginn": "2024-01-01"}).status_code == 303
    assert "ohne schriftlichen Vertrag" in client.get("/pruefliste").text
    assert post(client, url + "/bedingung", {"gueltig_ab": "", "nettomiete": "1"}).status_code == 422


def test_lease_desk_missing_shows_a_clear_page(client, monkeypatch):
    monkeypatch.delenv(LD.ENV)
    r = client.get("/vertraege/lease-desk")
    assert r.status_code == 503 and "COCKPIT_LEASEDESK_DB" in r.text
    assert client.get("/pruefliste").status_code == 200
