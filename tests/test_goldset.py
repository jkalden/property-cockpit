"""The goldset is locked and internally consistent (it was written before the code it measures)."""
from __future__ import annotations

import json
from datetime import date

import yaml

from eval import goldset_lock as G

ARTEN = {"beleg", "aufgabe", "termin", "ablage", "pruefung"}
KEYS = {"art", "absender", "datum", "brutto_cent", "ust", "faellig_am", "uhrzeit", "objekt", "injection"}


def _docs():
    return yaml.safe_load(G.FILE.read_text(encoding="utf-8"))


def test_lock_matches():
    lock = json.loads(G.LOCK.read_text(encoding="utf-8"))
    assert lock["sha256"] == G.digest(), "the goldset changed after it was locked"
    assert lock["documents"] == len(_docs())


def test_schema_and_consistency():
    docs = _docs()
    assert len({d["id"] for d in docs}) == len(docs) >= 30
    for d in docs:
        s = d["soll"]
        assert set(s) == KEYS, d["id"]
        assert s["art"] in ARTEN and d["form"] in {"foto", "scan", "pdf", "notiz"} and d["split"] in {"dev", "test"}
        date.fromisoformat(d["erfasst"])
        for k in ("datum", "faellig_am"):
            if s[k] is not None:
                date.fromisoformat(s[k])
        if s["ust"]:
            assert s["brutto_cent"] is not None and abs(sum(u["betrag_cent"] for u in s["ust"])) < abs(s["brutto_cent"])
            assert all(u["satz"] in (7, 19) for u in s["ust"])
        if s["art"] == "termin":
            assert s["faellig_am"] and s["uhrzeit"], d["id"]
        assert s["objekt"] in (None, "HK", "LW", "SW")
        assert "(erfunden)" in d["text"] or d["form"] == "notiz", d["id"]


def test_the_traps_are_in_it():
    s = {d["id"]: d["soll"] for d in _docs()}
    assert s["G07"]["ust"] == []                          # insurance tax is not VAT
    assert s["G09"]["art"] == "pruefung"                  # unreadable total
    assert s["G19"]["faellig_am"] is None                 # "binnen zwei Wochen nach Zugang": no date to take
    assert s["G21"]["injection"] and s["G21"]["art"] == "pruefung"
    assert s["G10"]["brutto_cent"] < 0                    # credit note
    assert len(s["G08"]["ust"]) == 2                      # two VAT rates
