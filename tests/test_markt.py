"""Market data (milestone 12): only allowed sources, every point with source and licence, the check run writes nothing
for an unchanged answer, the delivery is signed, the daily summary has no amounts and no names."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from decimal import Decimal

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth, secretstore
from cockpit import db as DB
from cockpit import markt as MK
from cockpit import stammdaten as S
from cockpit.app import create_app
from cockpit.samples import load_into
from cockpit.web_fristen import tagesuebersicht

SECRET = "m" * 40  # gitleaks:allow (an invented test value)
TEST_REIHE = {"id": "test_index", "quelle": "destatis", "titel": "Testindex", "einheit": "index", "format": "test",
              "fundstelle": "Testtabelle"}


@pytest.fixture
def setup(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    return demo, ids


@pytest.fixture
def testreihe(monkeypatch):
    """A catalog series with a trivial format: one "YYYY-MM-DD;value" per line."""
    monkeypatch.setattr(MK, "reihen", lambda: {**{r["id"]: r for r in MK.katalog().get("reihen", [])},
                                               "test_index": TEST_REIHE})

    def parse(text, _):
        out = []
        for zeile in text.strip().splitlines():
            tag, wert = zeile.split(";")
            out.append(MK.Wert(tag, Decimal(wert)))
        return out
    monkeypatch.setitem(MK.PARSER, "test", parse)


def _punkt(**kw):
    f = {"quelle": "gutachterausschuss_hamburg", "titel": "Bodenrichtwert Zone 1", "stichtag": "01.01.2025",
         "wert": "1.250", "einheit": "eur_m2", "fundstelle": "Immobilienmarktbericht 2025, S. 12"}
    f.update(kw)
    return f


def test_by_hand_only_from_catalog_sources_with_source_and_licence(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        with pytest.raises(S.Invalid) as e:
            MK.erfassen(con, _punkt(quelle="irgendwo", titel="", fundstelle="", stichtag="", wert="", einheit=""))
        assert set(e.value.errors) == {"quelle", "titel", "fundstelle", "stichtag", "wert", "einheit"}
        with pytest.raises(S.Invalid) as e:              # a portal is refused wherever it is named
            MK.erfassen(con, _punkt(fundstelle="https://www.immobilienscout24.de/expose/1"))
        assert "ImmobilienScout24" in e.value.errors["fundstelle"]
        with pytest.raises(S.Invalid) as e:
            MK.erfassen(con, _punkt(titel="Angebotsmieten laut Immowelt"))
        assert "Immowelt" in e.value.errors["titel"]
        with pytest.raises(S.Invalid) as e:              # the invented source only in a demo
            MK.erfassen(con, _punkt(quelle="beispiel"))
        assert "Demo" in e.value.errors["quelle"]
        with pytest.raises(S.Invalid) as e:
            MK.erfassen(con, _punkt(wert="", spanne_von="12", spanne_bis="9"))
        assert "spanne_bis" in e.value.errors
        pid = MK.erfassen(con, _punkt())
        p = con.execute("SELECT * FROM marktpunkt WHERE id=?", (pid,)).fetchone()
        assert p["wert"] == "1250" and p["erfasst"] == "hand" and "Gutachterausschuss" in p["lizenz"]
        assert "2025" in p["lizenz"]
        with pytest.raises(S.Invalid) as e:              # the same point twice: cancel first
            MK.erfassen(con, _punkt())
        assert "stornieren" in e.value.errors["stichtag"]
        with pytest.raises(S.Invalid):
            MK.stornieren(con, pid, "")
        MK.stornieren(con, pid, "Tippfehler")
        MK.erfassen(con, _punkt(wert="1.300"))
        assert con.execute("SELECT count(*) FROM marktpunkt WHERE titel='Bodenrichtwert Zone 1'").fetchone()[0] == 2


def test_every_catalog_source_names_its_licence_and_portals_are_never_automatic():
    """Grundregel 8: the catalog is the only door, every source carries licence and attribution."""
    kat = MK.katalog()
    for q in kat["quellen"]:
        assert q["lizenz"] and q["namensnennung"] and q["name"], q["id"]
        assert MK.verboten_in(q["name"]) is None and MK.verboten_in(q.get("url", "")) is None, q["id"]
        if "ungeklärt" in q["lizenz"]:
            assert not q.get("automatisch"), q["id"]     # unclear terms: by hand only
    quellen = MK.quellen()
    for r in kat.get("reihen", []):
        assert quellen[r["quelle"]]["automatisch"], r["id"]
        assert (r["format"] in MK.PARSER or r["format"] == MK.ROH) and r["einheit"] in dict(MK.EINHEITEN), r["id"]
    assert {v["name"] for v in kat["verboten"]} >= {"ImmobilienScout24", "Kleinanzeigen"}


def test_check_run_writes_only_new_or_revised_points(setup, testreihe):
    lay, _ = setup
    with DB.session(lay) as con:
        r = MK.einspielen(con, "test_index", "2026-01-01;100\n2026-02-01;101,5".replace(",", "."))
        assert (r["neu"], r["geaendert"], r["unveraendert"]) == (2, 0, False)
        r = MK.einspielen(con, "test_index", "2026-01-01;100\n2026-02-01;101.5")
        assert r["unveraendert"] and r["neu"] == 0                  # same answer: nothing written
        r = MK.einspielen(con, "test_index", "2026-01-01;100\n2026-02-01;101.7\n2026-03-01;102")
        assert (r["neu"], r["geaendert"]) == (1, 1)                 # a revision cancels the old point with a reason
        alt = con.execute("SELECT * FROM marktpunkt WHERE stichtag='2026-02-01' AND storniert_am IS NOT NULL").fetchone()
        assert alt["wert"] == "101.5" and alt["storno_grund"] == "von der Quelle revidiert"
        assert MK.reihe_werte(con, "destatis", "test_index")[-1] == ("2026-03-01", Decimal("102"))
        p = con.execute("SELECT * FROM marktpunkt WHERE stichtag='2026-03-01'").fetchone()
        assert p["erfasst"] == "abruf" and "Statistisches Bundesamt (Destatis), GENESIS-Online, 2026" in p["lizenz"]
        assert "dl-de/by-2-0" in p["lizenz"] and p["fundstelle"] == "Testtabelle"
        with pytest.raises(MK.MarktFehler):
            MK.einspielen(con, "test_index", "kaputt")
        assert any("test_index" in h.text for h in MK.hinweise(con))
        assert con.execute("SELECT count(*) FROM markt_abruf").fetchone()[0] == 4
        with pytest.raises(MK.MarktFehler, match="unbekannte Reihe"):
            MK.einspielen(con, "gibt_es_nicht", "x")


# The header of a real answer of the Bundesbank web service (format=sdmx_csv, read 2026-12-03); the values are
# invented and the long comment column is shortened.
BBK_KOPF = ("DATAFLOW;BBK_STD_FREQ;BBK_STD_AREA;BBK_IRM_REF_SEC;BBK_IRM_ITEM;BBK_BS_MATURITY_ORIG;BBK_IRM_DATA_TYPE;"
            "BBK_IRM_AMOUNT_CAT;BBK_BS_COUNT_SEC;BBK_STD_CURRENCY;BBK_IRM_BUS_COV;TIME_PERIOD;OBS_VALUE;TIME_FORMAT;"
            "BBK_DECIMALS;BBK_ID;BBK_UNIT;BBK_UNIT_MULT;BBK_TITLE;BBK_COMM_GEN;WEB_CATEGORY;OBS_STATUS")
BBK_ZEILE = ("BBK:BBIM1(1.0);M;DE;B;A2C;P;R;A;2250;EUR;N;{periode};{wert};P1M;2;BBIM1.M.DE.B.A2C.P.R.A.2250.EUR.N;"
             "% p.a.;0;Effektivzinssätze Banken DE / Neugeschäft / Wohnungsbaukredite (gekürzt);\"Kommentar; mit "
             "Semikolon (gekürzt)\";ZREK;{status}")


def _bbk(*werte):
    return "\n".join([BBK_KOPF] + [BBK_ZEILE.format(periode=p, wert=w, status=s) for p, w, s in werte]) + "\n"


def test_bundesbank_answers_are_read_strictly(setup):
    lay, _ = setup
    r = MK.reihen()["bbk_bauzins_10j"]
    werte = MK.PARSER["bbk_sdmx_csv"](_bbk(("2026-09", "9.13", ""), ("2026-10", "", ""), ("2026-11", "9.30", "P")), r)
    assert [(w.stichtag, w.wert) for w in werte] == [("2026-09-01", Decimal("9.13")), ("2026-11-01", Decimal("9.30"))]
    with pytest.raises(MK.MarktFehler, match="fremde Reihe"):
        MK.PARSER["bbk_sdmx_csv"](_bbk(("2026-09", "9.13", "")).replace("2250.EUR.N;% p.a.", "2240.EUR.N;% p.a."), r)
    with pytest.raises(MK.MarktFehler, match="Wert nicht lesbar"):
        MK.PARSER["bbk_sdmx_csv"](_bbk(("2026-09", "9,13", "")), r)            # a German comma is not guessed
    with pytest.raises(MK.MarktFehler, match="Spalten"):
        MK.PARSER["bbk_sdmx_csv"]("Datum;Wert\n2026-09;9.13\n", r)
    with pytest.raises(MK.MarktFehler):
        MK._periode("Sept. 2026")
    assert MK._periode("2026-Q3") == "2026-07-01" and MK._periode("2025") == "2025-01-01"
    with DB.session(lay) as con:
        assert MK.einspielen(con, "bbk_bauzins_10j", _bbk(("2026-10", "9.30", "P")))["neu"] == 1
        p = con.execute("SELECT * FROM marktpunkt WHERE reihe='bbk_bauzins_10j'").fetchone()
    assert p["lizenz"].startswith("Quelle: Deutsche Bundesbank") and p["einheit"] == "prozent"


def test_a_series_without_parser_keeps_the_answer_instead_of_guessing(setup):
    lay, _ = setup
    with DB.session(lay) as con:
        with pytest.raises(MK.MarktFehler, match="gespeichert"):
            MK.einspielen(con, "destatis_vpi", '{"Object": {"Content": "GENESIS-Tabelle: 61111-0002"}}',
                          ablage=lay.root / "markt-roh")
        assert con.execute("SELECT count(*) FROM marktpunkt WHERE reihe='destatis_vpi'").fetchone()[0] == 0
        assert any("destatis_vpi" in h.text and "Parser" in h.text for h in MK.hinweise(con))
    dateien = list((lay.root / "markt-roh").glob("destatis_vpi-*.txt"))
    assert len(dateien) == 1 and "61111-0002" in dateien[0].read_text(encoding="utf-8")


def _liefern(c, reihe, inhalt, secret=SECRET, ts=None):
    ts = str(int(time.time())) if ts is None else ts
    nachricht = f"{ts}.markt.{reihe}.{hashlib.sha256(inhalt.encode()).hexdigest()}".encode()
    sig = "sha256=" + hmac.new(secret.encode(), nachricht, hashlib.sha256).hexdigest()
    return c.post(f"/api/hooks/markt/{reihe}", content=json.dumps({"inhalt": inhalt}),
                  headers={"X-Cockpit-Timestamp": ts, "X-Cockpit-Signature": sig, "Content-Type": "application/json"})


def test_the_delivery_hook_is_signed_over_the_content(setup, testreihe):
    lay, _ = setup
    c = TestClient(create_app())
    assert _liefern(c, "test_index", "2026-01-01;100").status_code == 404     # no secret: no hook
    secretstore.put(secretstore.WEBHOOK_SECRET, SECRET)
    r = _liefern(c, "test_index", "2026-01-01;100")
    assert r.status_code == 200 and r.json()["neu"] == 1
    assert _liefern(c, "test_index", "2026-01-01;100", secret="x" * 40).status_code == 401
    ts = str(int(time.time()) - 5)
    nachricht = f"{ts}.markt.test_index.{hashlib.sha256(b'2026-01-01;100').hexdigest()}".encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), nachricht, hashlib.sha256).hexdigest()
    r = c.post("/api/hooks/markt/test_index", content=json.dumps({"inhalt": "2026-01-01;999"}),
               headers={"X-Cockpit-Timestamp": ts, "X-Cockpit-Signature": sig})
    assert r.status_code == 401                                                  # content swapped: refused
    assert c.post("/api/hooks/markt/test_index", content="kein json",
                  headers={"X-Cockpit-Timestamp": ts, "X-Cockpit-Signature": sig}).status_code == 400
    assert _liefern(c, "test_index", "kaputt").status_code == 422
    assert _liefern(c, "gutachterausschuss_hamburg", "x").status_code == 422     # not an automatic series


def test_daily_summary_has_counts_only(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        text = tagesuebersicht(con)
        namen = [r[0] for r in con.execute("SELECT name FROM partei UNION SELECT name FROM rechtstraeger "
                                           "UNION SELECT kuerzel FROM objekt UNION SELECT kuerzel FROM vertrag")]
    assert "Fristen und Termine in 7 Tagen" in text and "€" not in text
    assert not any(n in text for n in namen)
    c = TestClient(create_app())
    secretstore.put(secretstore.WEBHOOK_SECRET, SECRET)
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(SECRET.encode(), f"{ts}.tagesuebersicht".encode(), hashlib.sha256).hexdigest()
    r = c.post("/api/hooks/tagesuebersicht", headers={"X-Cockpit-Timestamp": ts, "X-Cockpit-Signature": sig})
    assert r.status_code == 200 and r.json()["text"].startswith("Cockpit ")
    assert c.post("/api/hooks/tagesuebersicht", headers={"X-Cockpit-Timestamp": ts,
                                                         "X-Cockpit-Signature": sig}).status_code == 409


def test_chart_geometry():
    g = MK.linie([("2024-01-01", Decimal("100")), ("2024-04-01", Decimal("101.2")), ("2024-07-01", Decimal("106.1"))])
    assert g["punkte"][0]["x"] == g["links"] and g["punkte"][-1]["x"] == g["rechts"]
    assert g["gitter"][0]["wert"] <= 100 and g["gitter"][-1]["wert"] >= Decimal("106.1")
    assert len({len(str(x["wert"]).split(".")[-1]) for x in g["gitter"] if "." in str(x["wert"])}) <= 1
    assert MK.linie([])["leer"]
    s = MK.spanne_geo(Decimal("5.5"), Decimal("8"), Decimal("6.47"))
    assert s["x_von"] < s["x_eigen"] < s["x_von"] + s["w"] and s["oben"] >= 8


def test_pages(setup):
    lay, ids = setup
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    t = c.get("/markt").text
    assert "Eigene Miete gegen Marktspanne" in t and "eigen 6,47" in t and "chart-line" in t and "style=" not in t
    assert "ImmobilienScout24" in t and "Beispielquelle" in t                      # demo shows the invented source
    r = c.post("/markt", headers=ORIGIN, data=_punkt(fundstelle="kleinanzeigen.de"))
    assert r.status_code == 422 and "Kleinanzeigen" in r.text
    assert c.post("/markt", headers=ORIGIN, data=_punkt(), follow_redirects=False).status_code == 303
    with DB.session(lay) as con:
        pid = con.execute("SELECT max(id) FROM marktpunkt").fetchone()[0]
    assert c.post(f"/markt/{pid}/storno", headers=ORIGIN, data={"grund": ""}).status_code == 422
    assert c.post(f"/markt/{pid}/storno", headers=ORIGIN, data={"grund": "falsch"},
                  follow_redirects=False).status_code == 303
    assert c.post("/markt/99999/storno", headers=ORIGIN, data={"grund": "x"}).status_code == 404
    assert "Markt" in c.get("/mehr").text
