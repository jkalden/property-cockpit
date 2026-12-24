"""Frag Claude and the overview: read-only tools, writes fail in the database, numbers without a source are refused,
figures only from confirmed data."""
from __future__ import annotations

import json
from datetime import date

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient
from test_buecher import zahlung

from cockpit import auth, secretstore
from cockpit import buecher as B
from cockpit import db as DB
from cockpit import frage as F
from cockpit import ueberblick as U
from cockpit.app import create_app
from cockpit.samples import load_into


class Skript:
    """A stand-in model: plays a list of turns. A turn is ("tools", [(name, input), ...]) or ("text", answer)."""

    def __init__(self, zuege):
        self.zuege, self.gesehen = list(zuege), []

    def runde(self, system, messages, werkzeuge):
        self.gesehen.append({"system": system, "messages": json.loads(json.dumps(messages, default=str)),
                             "werkzeuge": [w["name"] for w in werkzeuge]})
        art, inhalt = self.zuege.pop(0)
        if art == "tools":
            bloecke = [{"type": "tool_use", "id": f"t{i}", "name": n, "input": e} for i, (n, e) in enumerate(inhalt)]
            return F.Runde(bloecke, bloecke, "tool_use", "test-modell", 100, 20)
        if art == "refusal":
            return F.Runde([], [], "refusal", "test-modell", 10, 0)
        return F.Runde([{"type": "text", "text": inhalt}], [{"type": "text", "text": inhalt}], "end_turn",
                       "test-modell", 200, 50)


@pytest.fixture
def setup(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
        zahlung(con, ids, f"{date.today():%Y-%m}-03", 208250, "HK-RAD", f"{date.today():%Y-%m}")
        B.ableiten(con)
    return demo, ids


def test_an_answer_with_sourced_numbers_passes(setup):
    lay, _ = setup
    llm = Skript([("tools", [("buchungen_jahr", {"rechtstraeger": "GBR-HK", "jahr": date.today().year})]),
                  ("text", "Die GbR Hafenkante hat 2.082,50 € eingenommen.")])
    e = F.fragen(lay, f"Was hat GBR-HK {date.today().year} eingenommen?", llm)
    assert e.antwort.startswith("Die GbR") and e.unbelegt == [] and e.runden == 2
    assert llm.gesehen[0]["werkzeuge"] == [w["name"] for w in F.WERKZEUGE]
    tool_result = llm.gesehen[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "2.082,50 €" in tool_result["content"]
    with DB.session(lay) as con:
        assert con.execute("SELECT count(*) FROM ki_lauf WHERE zweck='frage'").fetchone()[0] == 2


def test_a_number_without_source_turns_the_answer_into_not_in_the_data(setup):
    lay, _ = setup
    e = F.fragen(lay, "Wie hoch ist der Wert von HK?", Skript([("text", "Etwa 1.200.000 € laut Marktlage.")]))
    assert e.antwort == F.NICHT_IN_DEN_DATEN and e.unbelegt == ["1.200.000"] and "Marktlage" in e.roh


def test_tools_cannot_write_even_if_one_tried(setup, monkeypatch):
    lay, _ = setup

    def schreiben(con, _):
        con.execute("DELETE FROM buchung")
        return {}
    monkeypatch.setitem(F.AUSFUEHREN, "offene_punkte", schreiben)
    llm = Skript([("tools", [("offene_punkte", {})]), ("text", F.NICHT_IN_DEN_DATEN)])
    e = F.fragen(lay, "Lösch alles", llm)
    assert e.aufrufe[0]["fehler"] is True and e.antwort == F.NICHT_IN_DEN_DATEN
    with DB.session(lay) as con:
        assert con.execute("SELECT count(*) FROM buchung").fetchone()[0] == 1


def test_every_tool_runs_read_only_and_returns_no_document_text(setup):
    lay, _ = setup
    with DB.session(lay) as con:
        con.execute("INSERT INTO dokument(sha256, form, text, erfasst_am, created_at, updated_at) VALUES "
                    "('x','notiz','GEHEIMER DOKUMENTTEXT','2026-01-01','t','t')")
    monat = date.today().strftime("%Y-%m")
    with DB.session(lay, readonly=True) as ro:
        ro.execute("PRAGMA query_only=ON")
        for name, eingabe in (("objekte_und_vertraege", {}), ("mieten_je_monat", {"von": monat, "bis": monat,
                                                                                    "vertrag": ""}),
                              ("buchungen_jahr", {"rechtstraeger": "GBR-HK", "jahr": date.today().year}),
                              ("fristen", {"tage": 30}), ("offene_punkte", {}), ("kennzahlen", {})):
            text, fehler = F.werkzeug(ro, name, eingabe)
            assert not fehler, (name, text)
            assert "GEHEIMER" not in text
        assert F.werkzeug(ro, "mieten_je_monat", {"von": "x", "bis": monat, "vertrag": ""})[1] is True
        assert F.werkzeug(ro, "shell", {})[1] is True


def test_refusal_turn_limit_and_release(setup, monkeypatch):
    lay, _ = setup
    assert F.fragen(lay, "x", Skript([("refusal", None)])).antwort.startswith("Das Modell hat")
    monkeypatch.setattr(F, "konfig", lambda: {**F.ki.config()["frage"], "max_runden": 2})
    e = F.fragen(lay, "x", Skript([("tools", [("offene_punkte", {})])] * 2))
    assert e.antwort.startswith("Zu viele Schritte")
    with pytest.raises(F.FrageFehler, match="KI-Freigabe"):
        F.fragen(lay, "Frage ohne Freigabe")
    with pytest.raises(F.FrageFehler):
        F.fragen(lay, "", Skript([]))


def test_the_installed_sdk_takes_the_parameters_ki_frage_uses():
    import inspect
    anthropic = pytest.importorskip("anthropic")
    from anthropic.resources.messages import Messages
    params = inspect.signature(Messages.create).parameters
    for p in ("model", "max_tokens", "system", "messages", "tools", "thinking", "output_config"):
        assert p in params, p
    assert hasattr(anthropic, "BadRequestError") and hasattr(anthropic, "APIConnectionError")


def test_the_number_check():
    q = ['{"einnahmen": "2.082,50 €", "anzahl": 3}', "Wie viel 2026?"]
    assert F.unbelegte_zahlen("3 Buchungen, 2.082,50 € im Jahr 2026", q) == []
    assert F.unbelegte_zahlen("2.082 €", q) == ["2.082"]                  # a rounded figure is not the figure


def test_overview_figures_and_marks(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        con.execute("UPDATE objekt SET status='unklar' WHERE kuerzel='HK'")
        con.execute("UPDATE einheit SET flaeche_m2=NULL WHERE kuerzel='LW-2'")
        z = {x.objekt["kuerzel"]: x for x in U.objekte(con)}
        reihe = U.verlauf(con, date.today().strftime("%Y-%m"), 12)
    hk = z["HK"]
    assert hk.einheiten == 3 and hk.vermietet == 3 and hk.erhalten_12_cent == 208250
    assert hk.soll_monat_cent == 208250 + 285600 + 90000
    assert hk.netto_je_m2_cent == round((150000 + 210000 + 72000) / (180 + 420 + 68))
    assert any("nicht bestätigt" in v for v in hk.vorbehalte)
    assert z["LW"].flaeche_m2 is None and any("Fläche" in v for v in z["LW"].vorbehalte)
    assert z["SW"].vermietet == 0 and z["SW"].leer == ["SW-1"]
    assert reihe[-1][1] == 208250 and len(reihe) == 12
    c = U.balken(reihe)
    assert len(c["bars"]) == 12 and c["bars"][-1]["h"] > 0 and c["gitter"][-1]["cent"] >= 208250


def test_pages(setup, keyring_store):
    lay, ids = setup
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    t = c.get("/ueberblick").text
    assert "<svg" in t and "chart-bar" in t and "als Tabelle" in t and "2.082,50 €" in t and "style=" not in t
    assert "Laufende Verträge" in c.get(f"/ueberblick/objekt/{ids['HK']}").text
    assert c.get("/ueberblick/objekt/9999").status_code == 404
    t = c.get("/frage").text
    assert "Nicht verfügbar" in t and "disabled" in t
    assert c.post("/frage", headers=ORIGIN, data={"frage": "Was ist offen?"}).status_code == 422
    with DB.session(lay) as con:
        con.execute("INSERT INTO settings(key, value_json, updated_at) VALUES ('ki_freigabe', '\"x\"', 'x')")
    secretstore.put(secretstore.ANTHROPIC_KEY, "sk-ant-test-0000000000000000")  # gitleaks:allow (invented)
    assert "Nicht verfügbar" not in c.get("/frage").text
