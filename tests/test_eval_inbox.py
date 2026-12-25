"""The measurement itself: with perfect answers the pipeline loses nothing but what it drops on purpose, and the
grader cannot be fooled by an always-review or always-wrong answerer."""
from __future__ import annotations

from decimal import Decimal

import pytest

from cockpit import ki
from eval import run_inbox as R


def test_the_budget_caps_the_whole_run():
    class Teuer:
        rufe = 0

        def json(self, *a, **kw):
            self.rufe += 1
            return ki.Antwort({}, "m", "end_turn", kosten_usd=Decimal("0.6"))

    teuer = Teuer()
    llm = R.Gedeckelt(teuer, 1.00)
    llm.json(None, "", [], {})
    llm.json(None, "", [], {})                       # the call that crosses the cap still counts, then it stops
    with pytest.raises(ki.KiFehler, match="Budget"):
        llm.json(None, "", [], {})
    assert teuer.rufe == 2


def test_only_a_paid_run_is_saved_unasked(monkeypatch):
    """The README's table is made of the saved runs, so a free try must not add one."""
    gespeichert = []
    monkeypatch.setattr(R, "run", lambda modus, split, usd, write: gespeichert.append(write) or {"summary": {}})
    for args in (["--llm", "replay"], ["--llm", "oracle"], ["--llm", "record"], ["--llm", "oracle", "--speichern"]):
        R.main(args)
    assert gespeichert == [False, False, True, True]


def test_oracle_through_the_real_pipeline():
    rep = R.run("oracle", "all", write=False)
    s = rep["summary"]
    assert s["ohne_karte"] == 0 and s["art_richtig"] == 30 and s["falsch"] == 0
    # the only values lost belong to the document that addresses AI systems: it is never sent to a model
    lost = [(d["id"], f) for d in rep["documents"] for f, v in d["felder"].items() if v != "richtig"]
    assert lost == [("G21", "absender"), ("G21", "datum")]


def test_grader_punishes_wrong_values_and_counts_missing_ones():
    soll = {"art": "beleg", "absender": "A (erfunden)", "datum": "2026-01-02", "brutto_cent": 100,
            "ust": [{"satz": 19, "betrag_cent": 16}], "faellig_am": None, "uhrzeit": None, "objekt": None,
            "injection": False}
    leer = {"art": "pruefung", "absender": None, "datum": None, "brutto_cent": None, "ust": [], "faellig_am": None,
            "uhrzeit": None, "objekt": None, "injection": False}
    g = R.bewerten(soll, leer)
    assert g["art"] == "falsch" and g["brutto_cent"] == "fehlt" and g["ust"] == "fehlt" and g["faellig_am"] == "richtig"
    falsch = dict(leer, art="beleg", absender="a", brutto_cent=101, objekt="HK")
    g = R.bewerten(soll, falsch)
    assert g["art"] == "richtig" and g["absender"] == "richtig" and g["brutto_cent"] == "falsch" and g["objekt"] == \
        "falsch"
