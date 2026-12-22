"""The invented family is consistent and visibly invented."""
from __future__ import annotations

from decimal import Decimal

from cockpit.samples import load_family


def test_shares_add_up_and_point_at_known_holders():
    fam = load_family()
    ids = {p["id"] for p in fam["personen"]} | {r["id"] for r in fam["rechtstraeger"]}
    for r in fam["rechtstraeger"]:
        assert sum(Decimal(g["quote"]) for g in r["gesellschafter"]) == 100, r["id"]
        assert all(g["halter"] in ids for g in r["gesellschafter"]), r["id"]
    for o in fam["objekte"]:
        assert o["eigentuemer"] in ids, o["id"]


def test_visibly_invented():
    fam = load_family()
    assert "(erfunden)" in fam["name"]
    for o in fam["objekte"]:
        plz = o["anschrift"].split(",")[1].strip().split()[0]
        assert plz.startswith("00"), o["anschrift"]           # no German postcode starts with 00
    for p in fam["parteien"]:
        assert p["mail"].endswith(".example"), p
