"""Books and VAT pre-return drafts: bookings only from confirmed sources, no automatic split of mixed input tax,
every figure traceable, confirming and filing only by the owner."""
from __future__ import annotations

import json
from datetime import date

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth, karten
from cockpit import buecher as B
from cockpit import csvimport as C
from cockpit import db as DB
from cockpit import mieten as M
from cockpit import stammdaten as S
from cockpit import ustva as U
from cockpit.app import create_app
from cockpit.samples import load_into

# A test catalog with the shape of config/ustva.yaml (the real one: test_the_real_catalog_has_its_source_...).
KAT = {"quelle": "Testkatalog", "rundung": {"bemessungsgrundlage": "euro_abrunden", "steuer": "cent"},
       "felder": [{"kz": "81", "text": "Umsätze 19 %", "art": "bemessungsgrundlage", "steuer": "ust19", "satz": 19},
                  {"kz": "48", "text": "steuerfreie Vermietung", "art": "bemessungsgrundlage", "steuer": "frei_4_12"},
                  {"kz": "66", "text": "Vorsteuer", "art": "vorsteuer"},
                  {"kz": "39", "text": "Sondervorauszahlung", "art": "sondervorauszahlung"},
                  {"kz": "83", "text": "Vorauszahlung", "art": "ergebnis"}]}


@pytest.fixture
def setup(demo, monkeypatch):
    monkeypatch.setattr(U, "katalog", lambda jahr: KAT if jahr == 2026 else None)
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    return demo, ids


def zahlung(con, ids, tag, betrag_cent, vertrag, monat):
    konto = ids["konto:Mietkonto Hafenkante"]
    res = C.einfuegen(con, konto, [C.Zeile(1, tag, betrag_cent, "Mieter (erfunden)", "", f"Miete {monat}")], "t", "x")
    assert res["neu"] == 1
    uid = con.execute("SELECT max(id) FROM umsatz").fetchone()[0]
    return M.zuordnen(con, uid, ids["vertrag:" + vertrag], monat, betrag_cent)


def beleg(con, ids, brutto, ust, objekt="HK", rt="GBR-HK", datum="2026-11-20", aussteller="Dachdecker (erfunden)"):
    eid = con.execute("INSERT INTO dokument(sha256, form, text, erfasst_am, created_at, updated_at) "
                      "VALUES (?,?,?,?,?,?)", (f"{brutto}{aussteller}", "notiz", "x", datum, DB.now_utc(),
                                               DB.now_utc())).lastrowid
    con.execute("INSERT INTO eingang(dokument_id, art, status, vorschlag_json, entschieden_durch, created_at) "
                "VALUES (?,?,?,?,?,?)", (eid, "beleg", "offen", "{}", "regel", DB.now_utc()))
    kid = con.execute("SELECT max(id) FROM eingang").fetchone()[0]
    f = {"datum": datum, "brutto": brutto, "absender": aussteller, "objekt_id": str(ids[objekt]) if objekt else "",
         "rechtstraeger_id": str(ids[rt]) if rt else "", "kategorie": "Instandhaltung"}
    for i, (satz, betrag) in enumerate(ust):
        f[f"ust_satz_{i}"], f[f"ust_betrag_{i}"] = satz, betrag
    karten.annehmen(con, kid, "beleg", f)
    return con.execute("SELECT max(id) FROM beleg").fetchone()[0]


def test_rent_payments_become_income_with_contained_vat(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")        # (1500 + 250) * 1.19
        zahlung(con, ids, "2026-11-03", 90000, "HK-WHG", "2026-11")         # flat, no VAT
        assert B.ableiten(con) == {"neu": 2, "storniert": 0}
        rows = {r["text"].split()[0]: r for r in B.liste(con)}
    rad, whg = rows["HK-RAD"], rows["HK-WHG"]
    assert (rad["brutto_cent"], rad["netto_cent"], rad["ust_cent"], rad["steuer"]) == (208250, 175000, 33250, "ust19")
    assert (whg["netto_cent"], whg["ust_cent"], whg["steuer"]) == (90000, 0, "frei_4_12")
    assert rad["datum"] == "2026-11-03" and rad["datum_art"] == "zahlung" and rad["rechtstraeger_id"] == ids["GBR-HK"]


def test_a_reversed_assignment_reverses_the_booking_and_nothing_is_edited(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zid = zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
        B.ableiten(con)
        M.storno(con, zid, "falscher Monat")
        assert B.ableiten(con) == {"neu": 0, "storniert": 1}
        assert B.liste(con) == [] and len(B.liste(con, storniert=True)) == 1
        assert B.ableiten(con) == {"neu": 0, "storniert": 0}               # idempotent


def test_input_tax_full_none_or_a_question_never_split_by_the_cockpit(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        mixed = beleg(con, ids, "1190,00", [("19", "190,00")])                        # Hafenkante: mixed units
        only_exempt = beleg(con, ids, "119,00", [("19", "19,00")], objekt="SW", rt="GBR-HK", aussteller="A")
        no_object = beleg(con, ids, "59,50", [("19", "9,50")], objekt=None, aussteller="B")
        B.ableiten(con)
        by = {r["quelle_id"]: r for r in B.liste(con)}
        assert by[mixed]["vst_regel"] == "frage" and by[mixed]["vst_abziehbar_cent"] is None
        assert by[only_exempt]["vst_regel"] == "keine" and by[only_exempt]["vst_abziehbar_cent"] == 0
        assert by[no_object]["vst_regel"] == "frage"
        assert (by[mixed]["brutto_cent"], by[mixed]["netto_cent"], by[mixed]["ust_cent"]) == (-119000, -100000, -19000)
        assert any("Vorsteuer-Abzug festlegen" in h.text for h in B.fragen(con))
        with pytest.raises(S.Invalid) as ei:
            B.vorsteuer_anteil(con, mixed, "120", "")
        assert set(ei.value.errors) == {"prozent", "begruendung"}
        B.vorsteuer_anteil(con, mixed, "87,5", "Flächenschlüssel 600 von 668 m² (eigene Angabe)")
        neu = [r for r in B.liste(con) if r["quelle_id"] == mixed][0]
        assert neu["vst_regel"] == "anteil" and neu["vst_abziehbar_cent"] == 16625
        alt = [r for r in B.liste(con, storniert=True) if r["quelle_id"] == mixed and r["storniert_am"]][0]
        assert alt["ersetzt_durch"] == neu["id"] and alt["storno_grund"] == "Quelle geändert"


def test_a_vat_registered_entity_with_only_taxable_units_deducts_in_full(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        hk3 = con.execute("SELECT id FROM einheit WHERE kuerzel='HK-3'").fetchone()[0]
        con.execute("UPDATE einheit_ust SET option='ja' WHERE einheit_id=?", (hk3,))
        bid = beleg(con, ids, "1190,00", [("19", "190,00")])
        B.ableiten(con)
        b = [r for r in B.liste(con) if r["quelle_id"] == bid][0]
    assert b["vst_regel"] == "voll" and b["vst_abziehbar_cent"] == 19000


def test_draft_on_the_cash_basis_with_derivation_and_rounding(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
        zahlung(con, ids, "2026-11-04", 285600, "HK-LAGER", "2026-11")      # (2100 + 300) * 1.19
        zahlung(con, ids, "2026-11-03", 90000, "HK-WHG", "2026-11")
        zahlung(con, ids, "2026-12-02", 208250, "HK-RAD", "2026-12")        # next period
        mixed = beleg(con, ids, "1190,99", [("19", "190,16")])
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        B.ableiten(con)
        e = U.entwurf(con, sk, "2026-11")
        assert not e.fertig and "Vorsteuer-Abzug festlegen" in e.offen[0].text
        B.vorsteuer_anteil(con, mixed, "50", "Testangabe")
        e = U.entwurf(con, sk, "2026-11")
    assert e.fertig and e.basis == "ist"
    w = {x.kz: x for x in e.werte}
    assert w["81"].wert_cent == 415000 and len(w["81"].posten) == 2                 # 1750 + 2400 net, full euros
    assert "Steuer 19 % davon 788,50 €" in w["81"].erlaeuterung
    assert w["48"].wert_cent == 90000
    assert w["66"].wert_cent == 9508                                               # 50 % of 190,16
    assert w["83"].wert_cent == 78850 - 9508


def test_accrual_basis_counts_unpaid_rent_and_unclear_basis_blocks(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        con.execute("UPDATE steuerkonto SET versteuerung='unklar' WHERE id=?", (sk,))
        assert any("Soll- oder Ist" in h.text for h in U.entwurf(con, sk, "2026-11").offen)
        con.execute("UPDATE steuerkonto SET versteuerung='soll' WHERE id=?", (sk,))
        e = U.entwurf(con, sk, "2026-11")                                          # nothing paid at all
    w = {x.kz: x for x in e.werte}
    assert e.fertig and w["81"].wert_cent == 415000 and w["48"].wert_cent == 90000
    assert {p.ref.split(":")[1] for p in w["81"].posten} == {"2026-11"}


def test_no_catalog_no_draft(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        e = U.entwurf(con, sk, "2027-01")
    assert not e.fertig and e.werte == [] and "kein Kennzahlen-Katalog" in e.offen[0].text


def test_confirm_snapshot_change_detection_and_corrected_return(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zid = zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        fid = U.bestaetigen(con, sk, "2026-11")
        with pytest.raises(U.UstvaFehler, match="schon bestätigt"):
            U.bestaetigen(con, sk, "2026-11")
        werte = {w["kennzahl"]: w for w in U.gespeicherte_werte(con, fid)}
        assert werte["81"]["wert_cent"] == 175000 and werte["81"]["herleitung"][0]["typ"] == "buchung"
        with pytest.raises(S.Invalid):
            U.als_uebermittelt(con, fid, "2099-01-01")
        U.als_uebermittelt(con, fid, "2026-12-01")
        M.storno(con, zid, "doppelt erfasst")
        B.ableiten(con)
        e = U.entwurf(con, sk, "2026-11")
        assert e.hash() != U.aktueller_fall(con, sk, "2026-11")["werte_hash"]
        fid2 = U.bestaetigen(con, sk, "2026-11")
        f2 = U.aktueller_fall(con, sk, "2026-11")
        assert f2["id"] == fid2 and f2["fassung"] == 2 and f2["berichtigt"] == 1
        assert [f["status"] for f in U.faelle(con, sk, "2026-11")] == ["uebermittelt", "bestaetigt"]
        assert any("noch nicht als übermittelt" in h.text for h in U.hinweise(con))


def test_december_needs_the_special_prepayment_when_the_deadline_is_extended(setup):
    lay, ids = setup                                         # the sample GbR has Dauerfristverlängerung
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-12-03", 208250, "HK-RAD", "2026-12")
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        B.ableiten(con)
        e = U.entwurf(con, sk, "2026-12")
        assert not e.fertig and "Sondervorauszahlung 2026 eintragen" in e.offen[0].text
        assert {w.kz: w.wert_cent for w in U.entwurf(con, sk, "2026-11").werte}["39"] is None
        with pytest.raises(S.Invalid):
            U.sondervorauszahlung_setzen(con, sk, 2026, "")
        U.sondervorauszahlung_setzen(con, sk, 2026, "300,00")
        w = {x.kz: x.wert_cent for x in U.entwurf(con, sk, "2026-12").werte}
    assert w["39"] == 30000 and w["83"] == 33250 - 30000


def test_the_real_catalog_has_its_source_and_only_known_kinds():
    U._katalog_datei.cache_clear()
    jahre = U._katalog_datei()["jahre"]
    assert 2026 in jahre and 2027 not in jahre                      # 2027: form not published yet, not guessed
    k = jahre[2026]
    assert "BMF-Schreiben vom 29.12.2025" in k["quelle"]
    assert {f["art"] for f in k["felder"]} <= {"bemessungsgrundlage", "vorsteuer", "sondervorauszahlung", "ergebnis"}
    assert [f["kz"] for f in k["felder"]] == ["81", "86", "48", "66", "39", "83"]
    assert k["felder"][-1]["art"] == "ergebnis"
    assert all(f.get("steuer") in B.STEUER_TEXT for f in k["felder"] if f["art"] == "bemessungsgrundlage")


def test_paid_day_from_a_picked_bank_line_while_input_tax_stays_with_the_invoice(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        bid = beleg(con, ids, "1190,00", [("19", "190,00")], datum="2026-11-20")
        konto = ids["konto:Mietkonto Hafenkante"]
        C.einfuegen(con, konto, [C.Zeile(1, "2026-12-04", -119000, "Dachdecker (erfunden)", "", "Rechnung 7"),
                                 C.Zeile(2, "2026-12-05", -50000, "Sonst (erfunden)", "", "x")], "t", "y")
        kand = B.zahlung_kandidaten(con, bid)
        assert [k["buchungstag"] for k in kand] == ["2026-12-04"]
        with pytest.raises(S.Invalid):
            B.zahlung_setzen(con, bid, umsatz_id=kand[0]["id"] + 1)          # the 500 EUR line does not fit
        B.zahlung_setzen(con, bid, umsatz_id=kand[0]["id"])
        b = [r for r in B.liste(con) if r["quelle_id"] == bid][0]
        assert (b["datum"], b["datum_art"], b["rechnungsdatum"]) == ("2026-12-04", "zahlung", "2026-11-20")
        assert con.execute("SELECT ignoriert_grund FROM umsatz WHERE id=?", (kand[0]["id"],)).fetchone()[0] \
            == f"Zahlung zu Beleg {bid}"                                     # no longer an open rent line
        assert [k["id"] for k in B.zahlung_kandidaten(con, bid)] == [kand[0]["id"]]   # still listed for this one
        B.vorsteuer_anteil(con, bid, "100", "Test")
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        nov = {w.kz: w.wert_cent for w in U.entwurf(con, sk, "2026-11").werte}
        dez = {w.kz: w.wert_cent for w in U.entwurf(con, sk, "2026-12").werte}
    assert nov["66"] == 19000 and dez["66"] is None


def test_a_payment_reported_by_hand_has_no_payment_day(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        M.abfrage(con, ids["vertrag:LW-PHYSIO"], "2026-11", "eingegangen")
        B.ableiten(con)
        b = B.liste(con, rechtstraeger_id=ids["GBR-LW"])[0]
    assert b["datum"] is None and b["datum_art"] == "mietmonat" and b["brutto_cent"] == 191000


def test_pages(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
        bid = beleg(con, ids, "1190,00", [("19", "190,00")])
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    t = c.get("/buecher").text
    assert "HK-RAD 2026-11" in t and "Vorsteuer-Abzug festlegen" in t
    assert "Abzug offen" in c.get(f"/buecher/beleg/{bid}").text
    assert c.post(f"/buecher/beleg/{bid}/vorsteuer", headers=ORIGIN, data={"prozent": "x"}).status_code == 422
    r = c.post(f"/buecher/beleg/{bid}/vorsteuer", headers=ORIGIN, follow_redirects=False,
               data={"prozent": "80", "begruendung": "Flächen (Test)"})
    assert r.status_code == 303
    assert "2026-11" in c.get("/ustva").text
    t = c.get(f"/ustva/{sk}/2026-11").text
    assert "Kz 81" in t and "Entwurf bestätigen" in t and "Testkatalog" in t
    r = c.post(f"/ustva/{sk}/2026-11/bestaetigen", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303
    blatt = c.get(f"/ustva/{sk}/2026-11/blatt").text
    assert "1.750,00 €" in blatt and "keine Steuerberatung" in blatt
    assert c.post(f"/ustva/{sk}/2026-11/uebermittelt", headers=ORIGIN, data={"am": "kein datum"}).status_code == 422
    r = c.post(f"/ustva/{sk}/2026-11/uebermittelt", headers=ORIGIN, data={"am": date.today().isoformat()},
               follow_redirects=False)
    assert r.status_code == 303 and "übermittelt am" in c.get("/ustva").text
    assert c.get(f"/ustva/{sk}/2026-13").status_code == 404


def test_a_voided_receipt_reverses_its_booking_and_reopens_its_card(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        bid = beleg(con, ids, "1190,00", [("19", "190,00")])
        C.einfuegen(con, ids["konto:Mietkonto Hafenkante"],
                    [C.Zeile(1, "2026-12-04", -119000, "Dachdecker (erfunden)", "", "Rechnung 7")], "t", "y")
        uid = B.zahlung_kandidaten(con, bid)[0]["id"]
        B.zahlung_setzen(con, bid, umsatz_id=uid)
        with pytest.raises(S.Invalid, match="Grund"):
            B.beleg_stornieren(con, bid, " ")
        B.beleg_stornieren(con, bid, "Betrag vertippt")
        assert B.liste(con) == [] and karten.belege(con) == []                   # nothing deleted, only voided
        b = con.execute("SELECT * FROM beleg WHERE id=?", (bid,)).fetchone()
        assert b["storno_grund"] == "Betrag vertippt" and b["storniert_am"]
        assert con.execute("SELECT ignoriert_grund FROM umsatz WHERE id=?", (uid,)).fetchone()[0] is None
        k = karten.offene(con)[0]
        assert k["ergebnis_id"] is None and k["entschieden_am"] is None
        assert con.execute("SELECT status FROM dokument WHERE id=?", (k["dokument_id"],)).fetchone()[0] == "vorschlag"
        with pytest.raises(S.Invalid, match="schon storniert"):
            B.beleg_stornieren(con, bid, "nochmal")
        karten.annehmen(con, k["id"], "beleg", {"brutto": "1180,00", "datum": "2026-11-20",
                                                "rechtstraeger_id": str(ids["GBR-HK"])})
        B.ableiten(con)
        assert [x["brutto_cent"] for x in B.liste(con)] == [-118000]


def test_voiding_names_the_vat_return_that_counted_the_receipt(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        bid = beleg(con, ids, "1190,00", [("19", "190,00")])
        anderer = beleg(con, ids, "119,00", [], aussteller="B")
        B.vorsteuer_anteil(con, bid, "100", "Test")
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        U.als_uebermittelt(con, U.bestaetigen(con, sk, "2026-11"), "2026-12-01")
        assert U.faelle_mit_beleg(con, anderer) == []
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    url = f"/buecher/beleg/{bid}"
    assert url + "/storno" in c.get(url).text and f'href="{url}"' in c.get("/belege").text
    assert c.post(url + "/storno", headers=ORIGIN, data={"grund": ""}).status_code == 422
    assert c.post(url + "/storno", headers=ORIGIN, data={"grund": "doppelt"}, follow_redirects=False).status_code == 303
    t = c.get(url).text
    assert "Storniert" in t and "doppelt" in t and f'href="/ustva/{sk}/2026-11"' in t
    assert "/bezahlt" not in t and "/vorsteuer" not in t and url + "/storno" not in t
    with DB.session(lay) as con:
        U.bestaetigen(con, sk, "2026-11")                                         # the corrected return
        assert U.faelle_mit_beleg(con, bid) == []


def test_opening_a_page_writes_no_bookings_a_post_does(setup):
    lay, ids = setup
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")             # a source changes behind the app
        bid = beleg(con, ids, "1190,00", [("19", "190,00")])
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]

    def stand():
        with DB.session(lay) as con:
            return [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("buchung", "protokoll")]
    vorher = stand()
    for url in ("/buecher", f"/buecher/beleg/{bid}", "/ustva", f"/ustva/{sk}/2026-11", "/ueberblick",
                f"/ueberblick/objekt/{ids['HK']}", "/ueberblick/personen?jahr=2026", "/massnahmen",
                "/erklaerungen?jahr=2026", f"/erklaerungen/ust/{sk}/2026",
                f"/erklaerungen/v/{ids['GBR-HK']}/{ids['HK']}/2026", "/pruefliste"):
        assert c.get(url).status_code == 200, url
        assert stand() == vorher, url
    assert vorher[0] == 0
    # a source changed through the app: the books follow in the same request
    r = c.post("/mieten/abfrage", headers=ORIGIN, follow_redirects=False,
               data={"vertrag_id": str(ids["vertrag:LW-PHYSIO"]), "monat": "2026-11", "status": "eingegangen"})
    assert r.status_code == 303 and stand()[0] == 3
    assert "HK-RAD 2026-11" in c.get("/buecher").text


def test_the_app_brings_the_books_up_to_date_when_it_starts(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
    create_app()
    with DB.session(lay) as con:
        assert len(B.liste(con)) == 1


def test_bookings_hold_no_free_text_from_documents_beyond_the_issuer(setup):
    """The issuer name and category come from the owner-accepted card; document text never enters a booking."""
    lay, ids = setup
    with DB.session(lay) as con:
        beleg(con, ids, "119,00", [("19", "19,00")])
        B.ableiten(con)
        dump = json.dumps([dict(r) for r in con.execute("SELECT * FROM buchung")])
    assert "Dachdecker (erfunden)" in dump and '"x"' not in dump
