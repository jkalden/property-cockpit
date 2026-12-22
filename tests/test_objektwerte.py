"""Values, measures, yield, maintenance, lease terms and people side by side (milestone 11, part 2): every value
comes from the owner with its source, nothing is estimated, what cannot be counted is named."""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient
from test_buecher import beleg

from cockpit import auth
from cockpit import buecher as B
from cockpit import db as DB
from cockpit import erklaerungen as E
from cockpit import frage as F
from cockpit import objektwerte as W
from cockpit import stammdaten as S
from cockpit import ueberblick as U
from cockpit import vertraege as V
from cockpit.app import create_app
from cockpit.samples import load_into


@pytest.fixture
def setup(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    return demo, ids


def _eid(con, kuerzel):
    return con.execute("SELECT id FROM einheit WHERE kuerzel=?", (kuerzel,)).fetchone()[0]


def _zahlen(con):
    return {z.objekt["kuerzel"]: z for z in U.objekte(con)}


def test_a_value_needs_day_amount_method_and_source_and_is_cancelled_not_edited(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        with pytest.raises(S.Invalid) as e:
            W.wertansatz_neu(con, {"objekt_id": str(ids["SW"]), "wert": "0", "methode": "raten"})
        assert set(e.value.errors) == {"stichtag", "wert", "methode", "quelle"}
        alt = W.wertansatz_neu(con, {"objekt_id": str(ids["SW"]), "stichtag": "01.01.2020", "wert": "200.000",
                                     "methode": "kaufpreis", "quelle": "Kaufvertrag (erfunden)"})
        neu = W.wertansatz_neu(con, {"objekt_id": str(ids["SW"]), "stichtag": "2024-01-01", "wert": "250.000",
                                     "methode": "schaetzung", "quelle": "eigene Schätzung (erfunden)"})
        W.wertansatz_neu(con, {"objekt_id": str(ids["SW"]), "stichtag": (date.today() + timedelta(days=30))
                               .isoformat(), "wert": "999.999", "methode": "gutachten", "quelle": "künftig"})
        assert W.wertansatz_am(con, ids["SW"], date.today().isoformat())["id"] == neu   # latest up to today
        with pytest.raises(S.Invalid):
            W.wertansatz_stornieren(con, neu, " ")
        W.wertansatz_stornieren(con, neu, "Schätzung verworfen")
        assert W.wertansatz_am(con, ids["SW"], date.today().isoformat())["id"] == alt
        assert con.execute("SELECT count(*) FROM wertansatz WHERE objekt_id=?", (ids["SW"],)).fetchone()[0] == 3
        assert con.execute("SELECT count(*) FROM protokoll WHERE action='wertansatz_storno'").fetchone()[0] == 1


def test_gross_yield_only_with_a_value_and_known_rents(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        z = _zahlen(con)
        hk = z["HK"]
        assert hk.jahresmiete_cent == (150000 + 210000 + 72000) * 12
        assert hk.wert["wert_cent"] == 145000000
        assert hk.bruttorendite == (Decimal(hk.jahresmiete_cent) * 100 / 145000000).quantize(Decimal("0.01"))
        assert hk.bruttorendite == Decimal("3.58")
        assert z["SW"].wert is None and z["SW"].bruttorendite is None              # no value: no yield
        # a running lease with an unknown net rent: no annual rent, no yield, and it says why
        V.create(con, {"kuerzel": "SW-X", "beginn": "2024-01-01", "status": "unklar"}, [_eid(con, "SW-1")],
                 bedingung={"ust": "nein"})
        W.wertansatz_neu(con, {"objekt_id": str(ids["SW"]), "stichtag": "2024-01-01", "wert": "250.000",
                               "methode": "schaetzung", "quelle": "eigene Schätzung (erfunden)"})
        sw = _zahlen(con)["SW"]
        assert sw.jahresmiete_cent is None and sw.bruttorendite is None
        assert any("Jahresnettomiete nicht berechenbar" in v for v in sw.vorbehalte)


def test_lease_term_left_and_next_rent_change(setup):
    lay, ids = setup
    assert U._rest_monate(date(2026, 12, 3), "2028-06-30") == 18
    assert U._rest_monate(date(2026, 12, 3), "2027-01-02") == 0
    assert U._rest_monate(date(2026, 12, 3), "2026-01-01") == 0
    heute = date.today()
    ende = date(heute.year + 2, 6, 30).isoformat()
    stufe = date(heute.year + 1, 1, 1).isoformat()
    with DB.session(lay) as con:
        vid = V.create(con, {"kuerzel": "LW-BACK", "beginn": "2024-01-01", "ende": ende, "status": "bestaetigt"},
                       [_eid(con, "LW-2")], bedingung={"nettomiete": "900,00", "ust": "ja", "anpassung": "staffel",
                                                        "status": "bestaetigt"},
                       stufen=[{"gueltig_ab": stufe, "nettomiete": "950,00", "ust": "ja", "anpassung": "staffel",
                                "status": "bestaetigt"}])
        assert U.naechste_anpassung(con, vid, heute) == f"ab {stufe}: 950,00 €"
        assert U.naechste_anpassung(con, vid, date(heute.year + 1, 2, 1)) == \
            "Staffelmiete, keine weitere Stufe eingetragen"
        assert U.naechste_anpassung(con, ids["vertrag:HK-RAD"], heute) == "keine vereinbart"
        con.execute("UPDATE vertragsbedingung SET anpassung='index' WHERE vertrag_id=?", (ids["vertrag:HK-RAD"],))
        assert "nicht berechnet" in U.naechste_anpassung(con, ids["vertrag:HK-RAD"], heute)
        zeilen = U.laufzeiten(list(_zahlen(con).values()))
    assert zeilen[0]["v"]["kuerzel"] == "LW-BACK" and zeilen[0]["ende"] == ende    # soonest end first
    assert zeilen[0]["rest_monate"] == U._rest_monate(heute, ende)
    assert all(r["ende"] is None for r in zeilen[1:])


def test_maintenance_counts_only_paid_assigned_receipts_without_deductible_vat(setup):
    lay, ids = setup
    vorjahr = date.today().year - 1
    flaeche = Decimal(180 + 420 + 68)
    with DB.session(lay) as con:
        bid = beleg(con, ids, "1190,00", [("19", "190,00")], datum=f"{vorjahr}-06-10")
        beleg(con, ids, "500,00", [], datum=f"{vorjahr}-07-01", aussteller="Ohne Zahltag (erfunden)")
        B.ableiten(con)
        ih = U.instandhaltung(con, ids["HK"], vorjahr, flaeche)
        assert ih["cent"] == 0 and any("ohne Zahltag" in v for v in ih["vorbehalte"])
        B.zahlung_setzen(con, bid, am=f"{vorjahr}-06-20")
        ih = U.instandhaltung(con, ids["HK"], vorjahr, flaeche)
        assert ih["cent"] == 0 and any("ohne Zuordnung" in v and "Instandhaltung" in v for v in ih["vorbehalte"])
        E.kategorie_zuordnen(con, "Instandhaltung", "erhaltung", "Reparaturen (Test)")
        ih = U.instandhaltung(con, ids["HK"], vorjahr, flaeche)       # Hafenkante is mixed: input tax still open
        assert ih["cent"] == 0 and any("Vorsteuer" in v for v in ih["vorbehalte"])
        B.vorsteuer_anteil(con, bid, "60", "Flächenschlüssel (Test)")
        ih = U.instandhaltung(con, ids["HK"], vorjahr, flaeche)
        assert ih["cent"] == 119000 - 11400 and ih["anzahl"] == 1
        assert ih["je_m2_cent"] == B.runden(Decimal(107600) / flaeche)
        assert U.instandhaltung(con, ids["HK"], vorjahr, None)["je_m2_cent"] is None
        assert U.instandhaltung(con, ids["HK"], vorjahr - 1, flaeche)["cent"] == 0


def test_measures_with_source_for_planned_costs_and_receipts_the_owner_links(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        with pytest.raises(S.Invalid) as e:
            W.massnahme_neu(con, {"objekt_id": str(ids["HK"]), "titel": "Fenster", "kosten_plan": "1.000",
                                  "geplant_fuer": "Frühjahr", "status": "erledigt",
                                  "einheit_id": str(_eid(con, "LW-1"))})
        assert set(e.value.errors) == {"kosten_plan_quelle", "geplant_fuer", "erledigt_am", "einheit_id"}
        mid = W.massnahme_neu(con, {"objekt_id": str(ids["HK"]), "titel": "Fenster tauschen", "art": "investition",
                                    "geplant_fuer": "2027-03", "kosten_plan": "1.000",
                                    "kosten_plan_quelle": "Angebot (erfunden)"})
        hk = beleg(con, ids, "595,00", [("19", "95,00")], aussteller="Glaserei (erfunden)")
        lw = beleg(con, ids, "100,00", [], objekt="LW", rt="GBR-LW", aussteller="Andere (erfunden)")
        assert {b["id"] for b in W.beleg_kandidaten(con, mid)} >= {hk} and lw not in \
            {b["id"] for b in W.beleg_kandidaten(con, mid)}
        with pytest.raises(S.Invalid):
            W.beleg_zuordnen(con, mid, lw)                         # another property's receipt
        W.beleg_zuordnen(con, mid, hk)
        with pytest.raises(S.Invalid):
            W.beleg_zuordnen(con, mid, hk)                         # not twice
        assert W.ist_kosten(con, mid)["offen"] == 1                # not booked yet: not counted as without VAT
        B.ableiten(con)
        ist = W.ist_kosten(con, mid)
        assert ist["anzahl"] == 1 and ist["brutto_cent"] == 59500
        assert ist["ohne_vst_cent"] is None and ist["offen"] == 1  # mixed property: input tax undecided
        B.vorsteuer_anteil(con, hk, "100", "nur Gewerbe (Test)")
        assert W.ist_kosten(con, mid)["ohne_vst_cent"] == 50000
        f = {"objekt_id": str(ids["LW"]), "titel": "Fenster tauschen", "art": "investition", "status": "geplant"}
        with pytest.raises(S.Invalid):
            W.massnahme_aendern(con, mid, f)                       # receipts first
        W.beleg_loesen(con, mid, hk)
        W.massnahme_aendern(con, mid, {**f, "objekt_id": str(ids["HK"]), "status": "erledigt",
                                       "erledigt_am": "2026-11-30"})
        m = W.get(con, mid)
        assert m["status"] == "erledigt" and m["erledigt_am"] == "2026-11-30" and m["kosten_plan_cent"] is None
        assert con.execute("SELECT count(*) FROM protokoll WHERE tbl='massnahme'").fetchone()[0] >= 2


def test_people_side_by_side_look_through_values_income_and_the_owners_tax_figure(setup):
    lay, ids = setup
    jahr = date.today().year - 1
    with DB.session(lay) as con:
        with pytest.raises(S.Invalid):
            E.angabe_setzen(con, ids["NUF"], None, jahr, "est_festgesetzt", "1,00", "nur Personen")
        E.angabe_setzen(con, ids["KH"], None, jahr, "est_festgesetzt", "12.345,67", "Bescheid (erfunden)")
        leute = {p.rt["kuerzel"]: p for p in U.personen(con, jahr)}
    kh, oh = leute["KH"], leute["OH"]
    # KH: Hafenkante 50 % direct + 70 % of NUF's 50 % = 85 %; Lindenweg 25 %
    assert {w["objekt"]: w["anteil"] for w in kh.werte} == {"HK": Decimal(85), "LW": Decimal(25)}
    assert kh.vermoegen_cent == 145000000 * 85 // 100 + 92000000 * 25 // 100 and kh.vermoegen_vollstaendig
    assert kh.steuer["wert_cent"] == 1234567 and oh.steuer is None
    # OH: Seeweg has no value, so the sum is marked incomplete and Seeweg shows no amount
    assert not oh.vermoegen_vollstaendig and next(w for w in oh.werte if w["objekt"] == "SW")["cent"] is None
    assert oh.vermoegen_cent == 145000000 * 15 // 100 + 92000000 * 75 // 100
    assert "est_festgesetzt" not in E.ANGABEN                     # not part of any worksheet


def test_the_question_tool_reads_the_figures_on_a_read_only_connection(setup):
    lay, _ = setup
    with DB.session(lay) as con:
        B.ableiten(con)
    with DB.session(lay, readonly=True) as ro:
        ro.execute("PRAGMA query_only=ON")
        text, fehler = F.werkzeug(ro, "kennzahlen", {})
    assert not fehler, text
    d = {o["objekt"]: o for o in json.loads(text)["objekte"]}
    assert d["HK"]["bruttorendite"] == "3,58 %" and d["HK"]["wertansatz"]["wert"] == "1.450.000,00 €"
    assert d["SW"]["wertansatz"] == "keiner"
    assert d["HK"]["massnahmen"][0]["titel"] == "Dach der Lagerhalle sanieren"


def test_pages(setup, keyring_store):
    lay, ids = setup
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    t = c.get("/ueberblick").text
    assert "3,58 %" in t and "kein Wertansatz" in t and "Laufzeiten" in t and "style=" not in t
    hk = f"/ueberblick/objekt/{ids['HK']}"
    t = c.get(hk).text
    assert "Wertansätze" in t and "Dach der Lagerhalle" in t and "100 % %" not in t
    r = c.post(f"{hk}/wertansatz", headers=ORIGIN, data={"stichtag": "", "wert": "1"})
    assert r.status_code == 422 and "Quelle nötig" in r.text
    r = c.post(f"{hk}/wertansatz", headers=ORIGIN, data={"stichtag": "2026-01-01", "wert": "1.500.000",
                                                         "methode": "schaetzung", "quelle": "Test"},
               follow_redirects=False)
    assert r.status_code == 303
    assert "1.500.000,00 €" in c.get(hk).text
    t = c.get("/ueberblick/personen").text
    assert "KH" in t and "OH" in t and "unvollständig" in t and "berechnet keine Einkommensteuer" in t
    assert "Barrierefreier Zugang" in c.get("/massnahmen").text
    r = c.post("/massnahmen", headers=ORIGIN, data={"objekt_id": str(ids["SW"]), "titel": "Bad"},
               follow_redirects=False)
    assert r.status_code == 303
    t = c.get(r.headers["location"]).text
    assert "Bad" in t and "Noch kein Beleg zugeordnet" in t
    assert c.post("/massnahmen", headers=ORIGIN, data={"titel": ""}).status_code == 422
    assert c.get("/massnahmen/9999").status_code == 404
    assert "Steuer laut Einkommensteuerbescheid" in c.get("/erklaerungen/angaben").text
