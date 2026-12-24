"""Annual worksheet core: cash-basis Posten from confirmed bookings, judgments as the owner's answers, split to
partners only from holdings valid all year."""
from __future__ import annotations

from decimal import Decimal

import pytest
from test_buecher import beleg, zahlung

from cockpit import buecher as B
from cockpit import db as DB
from cockpit import erklaerungen as E
from cockpit import stammdaten as S
from cockpit.samples import load_into


@pytest.fixture
def setup(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    return demo, ids


def test_rent_splits_into_rent_service_charges_and_vat_by_the_lease_terms(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")     # 1500 rent + 250 charges, + 19 %
        zahlung(con, ids, "2026-11-03", 90000, "HK-WHG", "2026-11")      # 720 + 180, no VAT
        zahlung(con, ids, "2025-12-03", 90000, "HK-WHG", "2025-12")      # other year
        B.ableiten(con)
        j = E.jahreswerte(con, ids["GBR-HK"], None, 2026)
    p = j.posten
    assert p["miete_andere"].wert_cent == 150000 and p["miete_wohnung"].wert_cent == 72000
    assert p["umlagen"].wert_cent == 25000 + 18000 and p["ust_vereinnahmt"].wert_cent == 33250
    assert len(p["miete_wohnung"].belege) == 1


def test_expenses_count_when_paid_and_only_with_an_assigned_category(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        bid = beleg(con, ids, "1190,00", [("19", "190,00")], datum="2026-11-20")
        B.ableiten(con)
        j = E.jahreswerte(con, ids["GBR-HK"], None, 2026)
        assert any("Zahltag fehlt" in h.text for h in j.offen) and j.posten["erhaltung"].wert_cent == 0
        B.zahlung_setzen(con, bid, "2027-01-08")                         # paid in the next year
        j = E.jahreswerte(con, ids["GBR-HK"], None, 2026)
        assert not any("Zahltag" in h.text for h in j.offen) and j.posten["erhaltung"].wert_cent == 0
        j27 = E.jahreswerte(con, ids["GBR-HK"], None, 2027)
        assert any("Instandhaltung" in h.text and "zuordnen" in h.text for h in j27.offen)
        with pytest.raises(S.Invalid):
            E.kategorie_zuordnen(con, "Instandhaltung", "gibtsnicht")
        E.kategorie_zuordnen(con, "instandhaltung", "erhaltung", "laufende Reparaturen")
        j27 = E.jahreswerte(con, ids["GBR-HK"], None, 2027)
    assert j27.posten["erhaltung"].wert_cent == 119000 and j27.posten["vorsteuer_gezahlt"].wert_cent == 19000


def test_depreciation_and_tax_office_payments_are_the_owners_answers(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        j = E.jahreswerte(con, ids["GBR-HK"], ids["HK"], 2026)
        assert j.posten["afa"].wert_cent is None and sum("deine Angabe fehlt" in h.text for h in j.offen) == 3
        with pytest.raises(S.Invalid) as ei:
            E.angabe_setzen(con, ids["GBR-HK"], ids["HK"], 2026, "afa", "", "")
        assert set(ei.value.errors) == {"betrag", "begruendung"}
        E.angabe_setzen(con, ids["GBR-HK"], ids["HK"], 2026, "afa", "4.800,00", "2 % von 240.000 (Gebäudeanteil)")
        E.angabe_setzen(con, ids["GBR-HK"], ids["HK"], 2026, "afa", "4.900,00", "korrigiert")      # latest counts
        a = E.jahreswerte(con, ids["GBR-HK"], ids["HK"], 2026).posten["afa"]
    assert a.wert_cent == 490000 and "korrigiert" in a.erlaeuterung


def test_split_only_for_holdings_valid_all_year(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        anteile, fragen = E.verteilung(con, ids["GBR-HK"], 2026)
        assert not fragen and [(a.halter, a.quote) for a in anteile] == [("KH", Decimal("50")), ("NUF", Decimal("50"))]
        geteilt = [v for _, v in E.verteilen(100001, anteile)]
        assert sum(geteilt) == 100001 and sorted(geteilt) == [50000, 50001]          # cents never lost
        con.execute("UPDATE beteiligung SET gueltig_von='2026-07-01' WHERE ziel_rt_id=? AND halter_id=?",
                    (ids["GBR-HK"], ids["KH"]))
        anteile, fragen = E.verteilung(con, ids["GBR-HK"], 2026)
    assert anteile == [] and "ändert sich im Jahr 2026" in fragen[0].text


def _alles_angegeben(con, rt, objekt, jahr):
    for key, wert in (("afa", "4.800,00"), ("ust_an_fa", "0"), ("ust_vom_fa", "0")):
        E.angabe_setzen(con, rt, objekt if key == "afa" else None, jahr, key, wert, "Test")


def test_partnership_worksheet_with_split_confirm_and_filed(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2025-11-03", 208250, "HK-RAD", "2025-11")
        B.ableiten(con)
        b = E.anlage_v(con, ids["GBR-HK"], ids["HK"], 2025)
        assert b.form == "fe_v_objekt" and not b.fertig and b.verteilung
        _alles_angegeben(con, ids["GBR-HK"], ids["HK"], 2025)
        b = E.anlage_v(con, ids["GBR-HK"], ids["HK"], 2025)
        assert b.fertig, [h.text for h in b.offen]
        z = {x.text: x for x in b.zeilen}
        assert z["Mieteinnahmen für andere Räume (ohne Umlagen und USt)"].wert_cent == 150000
        assert z["Umlagen (laufend)"].wert_cent == 25000 and z["Vereinnahmte Umsatzsteuer"].wert_cent == 33250
        assert z["Überschuss"].wert_cent == 208250 - 480000
        assert z["Vom Finanzamt erstattete Umsatzsteuer (Zeile nicht belegt)"].zeile is None
        assert sum(v for _, v in b.verteilung) == 208250 - 480000
        aid = E.bestaetigen(con, b)
        with pytest.raises(S.Invalid):
            E.bestaetigen(con, E.anlage_v(con, ids["GBR-HK"], ids["HK"], 2025))   # same values
        E.als_uebermittelt(con, aid, "2026-07-15")
        assert E.aktuelles(con, "fe_v_objekt", ids["GBR-HK"], ids["HK"], 2025)["status"] == "uebermittelt"


def test_person_gets_anlage_v_with_form_numbers_and_no_split(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        bid = beleg(con, ids, "238,00", [("19", "38,00")], objekt="SW", rt="OH", datum="2025-05-02",
                    aussteller="Hausverwaltung (erfunden)")
        B.zahlung_setzen(con, bid, "2025-05-10")
        E.kategorie_zuordnen(con, "Instandhaltung", "nicht_umgelegt")
        _alles_angegeben(con, ids["OH"], ids["SW"], 2025)
        assert E.objekte_des_jahres(con, ids["OH"], 2025) == [ids["SW"]]
        b = E.anlage_v(con, ids["OH"], ids["SW"], 2025)
    assert b.form == "anlage_v" and b.fertig and b.verteilung == []
    kz = {x.kz: x.wert_cent for x in b.zeilen if x.kz}
    assert kz["48"] == 23800 and kz["59"] == 3800 and kz["30"] == 480000


def test_no_catalog_no_worksheet(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        b = E.anlage_v(con, ids["GBR-HK"], ids["HK"], 2026)                  # FE-V 2026 not published
    assert not b.fertig and b.zeilen == [] and "kein Zeilenkatalog" in b.offen[0].text


def test_annual_vat_against_the_filed_pre_returns(setup):
    from cockpit import ustva as U
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2026-11-03", 208250, "HK-RAD", "2026-11")
        sk = con.execute("SELECT id FROM steuerkonto WHERE rechtstraeger_id=?", (ids["GBR-HK"],)).fetchone()[0]
        B.ableiten(con)
        b = E.ust_jahr(con, sk, 2026)
        z = {x.kz: x.wert_cent for x in b.zeilen if x.kz}
        assert z["177"] == 175000 and z["816"] == 33250 and not b.fertig
        assert "nicht als übermittelt markiert" in b.offen[-1].text
        fid = U.bestaetigen(con, sk, "2026-11")
        U.als_uebermittelt(con, fid, "2026-12-01")
        soll = [x for x in E.ust_jahr(con, sk, 2026).zeilen if x.text.startswith("Vorauszahlungssoll")][0]
    assert soll.wert_cent == 33250


def test_worksheet_pages(setup):
    from conftest import ORIGIN, PASS
    from fastapi.testclient import TestClient

    from cockpit import auth
    from cockpit.app import create_app
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2025-11-03", 208250, "HK-RAD", "2025-11")
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    t = c.get("/erklaerungen?jahr=2025").text
    assert "Anlage FE-V-Objekt (Feststellung, je Grundstück) HK" in t and "USt-Jahreserklärung" in t
    url = f"/erklaerungen/v/{ids['GBR-HK']}/{ids['HK']}/2025"
    t = c.get(url).text
    assert "deine Angabe fehlt" in t and "Arbeitsblatt bestätigen" not in t
    assert c.post(url + "/bestaetigen", headers=ORIGIN).status_code == 422
    for key, obj in (("afa", str(ids["HK"])), ("ust_an_fa", ""), ("ust_vom_fa", "")):
        r = c.post("/erklaerungen/angaben", headers=ORIGIN, follow_redirects=False,
                   data={"jahr": "2025", "rechtstraeger_id": str(ids["GBR-HK"]), "objekt_id": obj,
                         "schluessel": key, "betrag": "100,00", "begruendung": "Test"})
        assert r.status_code == 303
    assert c.post("/erklaerungen/angaben", headers=ORIGIN, data={"jahr": "2025", "rechtstraeger_id": str(ids["GBR-HK"]),
                  "schluessel": "afa", "betrag": "1", "begruendung": "x"}).status_code == 422      # AfA needs a property
    t = c.get(url).text
    assert "Arbeitsblatt bestätigen" in t and "Verteilung auf die Beteiligten" in t
    assert c.post(url + "/bestaetigen", headers=ORIGIN, follow_redirects=False).status_code == 303
    assert "Als übermittelt markieren" in c.get(url).text
    assert c.post("/erklaerungen/kategorien", headers=ORIGIN, data={"kategorie": "X", "posten": "nein"}).status_code \
        == 422
