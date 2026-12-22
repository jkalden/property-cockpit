"""Master data: validation, holdings with validity, computed shares, review hints."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

import pytest

from cockpit import audit
from cockpit import db as DB
from cockpit import stammdaten as S
from cockpit.samples import load_into


@pytest.fixture
def con(real):
    with DB.session(real) as c:
        yield c


def rt(con, k, art="gbr", name=None):
    return S.create(con, "rechtstraeger", {"kuerzel": k, "name": name or k, "art": art, "status": "bestaetigt"})


def obj(con, k):
    return S.create(con, "objekt", {"kuerzel": k, "name": k, "status": "bestaetigt"})


# ── parsing and generic CRUD ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,val", [("12,5", "12.5"), ("1.234,5", "1234.5"), ("62", "62"), ("33.33", "33.33")])
def test_parse_decimal(raw, val):
    assert S.parse_decimal(raw) == Decimal(val)


@pytest.mark.parametrize("raw", ["abc", "1,2,3", "-5", "12 %x"])
def test_parse_decimal_refuses(raw):
    with pytest.raises(InvalidOperation):
        S.parse_decimal(raw)


def test_parse_date():
    assert S.parse_date("29.12.2022") == "2022-12-29" and S.parse_date("2026-01-03") == "2026-01-03"
    with pytest.raises(ValueError):
        S.parse_date("31.02.2026")


def test_required_and_unknown_choice(con):
    with pytest.raises(S.Invalid) as e:
        S.create(con, "rechtstraeger", {"kuerzel": "", "name": "X", "art": "aktiengesellschaft"})
    assert set(e.value.errors) == {"kuerzel", "art"}


def test_empty_means_unklar_and_status_defaults(con):
    rid = S.create(con, "rechtstraeger", {"kuerzel": "A", "name": "A", "art": "gbr"})
    row = S.get(con, S.ENTITIES["rechtstraeger"], rid)
    assert row["status"] == "unklar" and row["notiz"] is None


def test_unique_kuerzel(con):
    rt(con, "NUF")
    with pytest.raises(S.Invalid) as e:
        rt(con, "nuf")                                       # case-insensitive
    assert "kuerzel" in e.value.errors


def test_ref_must_exist(con):
    with pytest.raises(S.Invalid) as e:
        S.create(con, "einheit", {"objekt_id": "999", "kuerzel": "E1", "bezeichnung": "x", "art": "wohnung"})
    assert "objekt_id" in e.value.errors


def test_update_logs_before_and_after(con):
    rid = rt(con, "A")
    changed = S.update(con, "rechtstraeger", rid, {"name": "Neuer Name"})
    assert changed == {"name": ("A", "Neuer Name")}
    e = con.execute("SELECT before_json, after_json FROM protokoll WHERE action='aendern' AND row_id=?",
                    (rid,)).fetchone()
    assert json.loads(e[0]) == {"name": "A"} and json.loads(e[1]) == {"name": "Neuer Name"}
    assert S.update(con, "rechtstraeger", rid, {"name": "Neuer Name"}) == {}


def test_archive_never_deletes(con):
    rid = rt(con, "A")
    S.archive(con, "rechtstraeger", rid)
    assert S.rows(con, S.ENTITIES["rechtstraeger"]) == []
    assert S.get(con, S.ENTITIES["rechtstraeger"], rid)["archiviert_am"]


def test_iban_is_shortened_in_the_audit_log(con):
    a = rt(con, "A")
    S.create(con, "konto", {"inhaber_id": str(a), "bezeichnung": "Miete", "iban": "XX00 1111 2222 3333 4444 55"})
    after = con.execute("SELECT after_json FROM protokoll WHERE tbl='konto'").fetchone()[0]
    assert "1111" not in after and "XX00" in after


# ── holdings ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_change_closes_the_old_row_the_day_before(con):
    p, g = rt(con, "P", "person"), rt(con, "G")
    b1 = S.add_beteiligung(con, p, f"rt:{g}", "100", "2020-01-01", status="bestaetigt")
    b2 = S.change_beteiligung(con, b1, "38", "2022-12-29", "Schenkungsvertrag")
    old = con.execute("SELECT * FROM beteiligung WHERE id=?", (b1,)).fetchone()
    new = con.execute("SELECT * FROM beteiligung WHERE id=?", (b2,)).fetchone()
    assert old["quote"] == "100" and old["gueltig_bis"] == "2022-12-28" and old["ersetzt_durch"] == b2
    assert new["quote"] == "38" and new["gueltig_von"] == "2022-12-29" and new["status"] == "unklar"
    with pytest.raises(S.Invalid):
        S.change_beteiligung(con, b1, "50", "2024-01-01")    # already replaced


def test_change_needs_a_later_date(con):
    p, g = rt(con, "P", "person"), rt(con, "G")
    b = S.add_beteiligung(con, p, f"rt:{g}", "50", "2022-01-01")
    with pytest.raises(S.Invalid) as e:
        S.change_beteiligung(con, b, "40", "2021-06-01")
    assert "ab" in e.value.errors


@pytest.mark.parametrize("raw,stored", [("100", "100"), ("12,50", "12.5"), ("33,333", "33.333"), ("25 %", "25")])
def test_quote_is_stored_plainly(con, raw, stored):
    p, g = rt(con, "P", "person"), rt(con, "G")
    b = S.add_beteiligung(con, p, f"rt:{g}", raw)
    assert con.execute("SELECT quote FROM beteiligung WHERE id=?", (b,)).fetchone()[0] == stored


@pytest.mark.parametrize("q", ["0", "100,01", "-3", "viel"])
def test_quote_bounds(con, q):
    p, g = rt(con, "P", "person"), rt(con, "G")
    with pytest.raises(S.Invalid):
        S.add_beteiligung(con, p, f"rt:{g}", q)


def test_unknown_quote_is_allowed_and_flagged(con):
    p, g = rt(con, "P", "person"), rt(con, "G")
    S.add_beteiligung(con, p, f"rt:{g}", "")
    texts = [h.text for h in S.hinweise(con)]
    assert any("G: 1 Quote(n) unklar" in t for t in texts)


def test_no_self_holding_and_no_ring(con):
    a, b = rt(con, "A", "gmbh"), rt(con, "B")
    with pytest.raises(S.Invalid):
        S.add_beteiligung(con, a, f"rt:{a}", "10")
    S.add_beteiligung(con, a, f"rt:{b}", "25")
    with pytest.raises(S.Invalid, match="Ring"):
        S.add_beteiligung(con, b, f"rt:{a}", "10")


def test_direct_and_indirect_holding_is_not_a_ring(con):
    p, gmbh, gbr = rt(con, "P", "person"), rt(con, "GMBH", "gmbh"), rt(con, "GBR")
    S.add_beteiligung(con, gmbh, f"rt:{gbr}", "25")
    S.add_beteiligung(con, p, f"rt:{gbr}", "36")
    S.add_beteiligung(con, p, f"rt:{gmbh}", "62")            # must not be refused


def test_end(con):
    p, g = rt(con, "P", "person"), rt(con, "G")
    b = S.add_beteiligung(con, p, f"rt:{g}", "50", "2020-01-01")
    with pytest.raises(S.Invalid):
        S.end_beteiligung(con, b, "2019-01-01")
    S.end_beteiligung(con, b, "2025-12-31")
    assert con.execute("SELECT gueltig_bis FROM beteiligung WHERE id=?", (b,)).fetchone()[0] == "2025-12-31"


# ── computed shares ────────────────────────────────────────────────────────────────────────────────────────────────

def _by(lst):
    return {a.halter.split(" · ")[0]: a.anteil for a in lst}


def test_demo_family_shares(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
        res = S.anteile(con, "2026-12-01")
    assert _by(res[ids["HK"]]) == {"KH": Decimal("85"), "OH": Decimal("15")}     # 50 + 50*70%, 50*30%
    assert _by(res[ids["LW"]]) == {"OH": Decimal("75"), "KH": Decimal("25")}
    assert _by(res[ids["SW"]]) == {"OH": Decimal("100")}
    kh = [a for a in res[ids["HK"]] if a.halter.startswith("KH")][0]
    assert len(kh.pfad) == 2                                                      # directly and via the GmbH


def test_shares_follow_the_date(con):
    p1, p2, g, o = rt(con, "P1", "person"), rt(con, "P2", "person"), rt(con, "G"), obj(con, "O")
    S.add_beteiligung(con, g, f"obj:{o}", "100")
    b1 = S.add_beteiligung(con, p1, f"rt:{g}", "100", "2020-01-01")
    S.change_beteiligung(con, b1, "38", "2022-12-29")
    S.add_beteiligung(con, p2, f"rt:{g}", "62", "2022-12-29")
    assert _by(S.anteile(con, "2022-12-28")[o]) == {"P1": Decimal("100")}
    assert _by(S.anteile(con, "2022-12-29")[o]) == {"P1": Decimal("38"), "P2": Decimal("62")}


def test_unknown_quote_makes_the_share_unknown(con):
    p, g, o = rt(con, "P", "person"), rt(con, "G"), obj(con, "O")
    S.add_beteiligung(con, g, f"obj:{o}", "100")
    S.add_beteiligung(con, p, f"rt:{g}", "")
    a = S.anteile(con)[o][0]
    assert a.anteil is None and a.unklar_grund == "Quote unklar"


def test_company_without_shareholders_is_an_end_holder(con):
    g, o = rt(con, "G", "gmbh"), obj(con, "O")
    S.add_beteiligung(con, g, f"obj:{o}", "100")
    a = S.anteile(con)[o][0]
    assert a.anteil == 100 and a.unklar_grund == "Gesellschafter nicht erfasst"


# ── VAT option ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_ust_option_history(con):
    o = obj(con, "O")
    e = S.create(con, "einheit", {"objekt_id": str(o), "kuerzel": "E", "bezeichnung": "Laden", "art": "laden"})
    assert S.ust_am(con, e, "2026-01-01") == "unklar"
    S.set_ust(con, e, "nein", "2020-01-01")
    with pytest.raises(S.Invalid):
        S.set_ust(con, e, "ja")                               # a change needs a date
    S.set_ust(con, e, "ja", "2025-07-01", "Nachtrag Mietvertrag")
    assert S.ust_am(con, e, "2025-06-30") == "nein" and S.ust_am(con, e, "2025-07-01") == "ja"
    assert [u["option"] for u in S.ust_history(con, e)] == ["ja", "nein"]


# ── review hints ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_hints(con):
    p, g = rt(con, "P", "person"), rt(con, "G")
    obj(con, "O")
    S.add_beteiligung(con, p, f"rt:{g}", "60")
    texts = " | ".join(h.text for h in S.hinweise(con))
    assert "G: die Quoten ergeben 60 % statt 100 %" in texts
    assert "G: kein Steuerkonto erfasst" in texts
    assert "O: kein Eigentümer erfasst" in texts and "O: keine Einheit erfasst" in texts


def test_demo_loader_only_for_demo(real):
    with DB.session(real) as con:
        with pytest.raises(RuntimeError, match="demo"):
            load_into(con, real)


def test_every_write_is_logged(con):
    before = con.execute("SELECT count(*) FROM protokoll").fetchone()[0]
    p, g = rt(con, "P", "person"), rt(con, "G")
    b = S.add_beteiligung(con, p, f"rt:{g}", "50")
    S.set_beteiligung_status(con, b, "bestaetigt", "Vertrag")
    pp = S.create(con, "pruefpunkt", {"frage": "Wer?"})
    S.answer(con, pp, "Klaus")
    actions = [r["action"] for r in audit.recent(con, 10)]
    assert con.execute("SELECT count(*) FROM protokoll").fetchone()[0] - before == 6
    assert actions[:2] == ["beantworten", "anlegen"]
