"""The master data pages, through the web app with plain form posts."""
from __future__ import annotations

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth, cli
from cockpit import db as DB
from cockpit.app import create_app
from cockpit.samples import load_into


@pytest.fixture
def demo_client(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    auth.set_passphrase(demo, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    c.ids = ids
    return c


def post(c, url, data):
    return c.post(url, data=data, headers=ORIGIN, follow_redirects=False)


def test_pages_render(demo_client):
    c, ids = demo_client, demo_client.ids
    for url in ["/", "/stammdaten", "/anteile", "/anteile?stichtag=2026-01-01", "/pruefliste",
                f"/e/rechtstraeger/{ids['NUF']}", f"/e/rechtstraeger/{ids['KH']}", f"/e/objekt/{ids['HK']}",
                "/neu/rechtstraeger", "/neu/einheit?objekt_id=1", "/neu/beteiligung?ziel=obj:1", "/e/einheit/1",
                "/e/steuerkonto/1", "/e/konto/1", "/e/partei/1", "/e/vorgang/1", "/e/pruefpunkt/1",
                "/e/beteiligung/1"]:
        r = c.get(url)
        assert r.status_code == 200, (url, r.status_code)
        assert "<script" not in r.text


def test_shares_page(demo_client):
    t = demo_client.get("/anteile?stichtag=2026-12-01").text
    assert "85 %" in t and "15 %" in t and "GBR-HK → NUF → KH" in t


def test_create_edit_archive(demo_client):
    c = demo_client
    r = post(c, "/neu/rechtstraeger", {"kuerzel": "NEU", "name": "Neue GbR", "art": "gbr", "status": "unklar"})
    assert r.status_code == 303
    url = r.headers["location"]
    assert post(c, url, {"kuerzel": "NEU", "name": "Neue GbR mbH", "art": "gbr", "status": "unklar"}).status_code == 303
    assert "Neue GbR mbH" in c.get(url).text
    assert post(c, url + "/archivieren", {}).status_code == 303
    assert "Neue GbR mbH" not in c.get("/stammdaten").text


def test_invalid_form_shows_errors(demo_client):
    r = post(demo_client, "/neu/rechtstraeger", {"kuerzel": "NUF", "name": "", "art": "gbr"})
    assert r.status_code == 422 and "Pflichtfeld" in r.text


def test_holding_flow(demo_client):
    c, ids = demo_client, demo_client.ids
    r = post(c, "/neu/beteiligung", {"halter_id": str(ids["OH"]), "ziel": f"obj:{ids['HK']}", "quote": "5",
                                     "gueltig_von": "2027-01-01", "status": "unklar"})
    assert r.status_code == 303 and r.headers["location"] == f"/e/objekt/{ids['HK']}"
    assert "HK (Eigentum)" not in c.get("/pruefliste").text    # starts in 2027, so today's sum is still 100 %
    assert "20 %" in c.get("/anteile?stichtag=2027-02-01").text   # OH: 15 % through the GbR plus 5 % directly
    bid = max(b["id"] for b in _bets(c))
    assert post(c, f"/e/beteiligung/{bid}/aendern", {"quote": "7", "ab": "2026-01-01"}).status_code == 422
    assert post(c, f"/e/beteiligung/{bid}/beenden", {"bis": "2027-06-30"}).status_code == 303
    assert "2027-01-01 bis 2027-06-30" in c.get(f"/e/beteiligung/{bid}").text


def _bets(c):
    from cockpit import paths
    with DB.session(paths.current()) as con:
        return [dict(r) for r in con.execute("SELECT * FROM beteiligung")]


def test_ust_flow(demo_client):
    c = demo_client
    assert post(c, "/e/einheit/1/ust", {"option": "nein", "ab": ""}).status_code == 422    # change needs a date
    assert post(c, "/e/einheit/1/ust", {"option": "nein", "ab": "2027-01-01"}).status_code == 303
    assert "2027-01-01 bis offen" in c.get("/e/einheit/1").text


def test_review_list_answer_and_reopen(demo_client):
    c = demo_client
    assert "D1" in c.get("/pruefliste").text
    assert post(c, "/e/pruefpunkt/1/antwort", {"antwort": "Ja, laut Nachtrag."}).status_code == 303
    t = c.get("/pruefliste").text
    assert "Ja, laut Nachtrag." in t
    assert post(c, "/e/pruefpunkt/1/wieder-oeffnen", {}).status_code == 303


def test_unknown_entity_is_404(demo_client):
    assert demo_client.get("/neu/protokoll").status_code == 404
    assert demo_client.get("/e/rechtstraeger/9999").status_code == 404


def test_master_data_needs_login(demo):
    c = TestClient(create_app())
    assert c.get("/stammdaten", follow_redirects=False).status_code == 303
    assert post(c, "/neu/rechtstraeger", {"kuerzel": "X", "name": "X", "art": "gbr"}).status_code == 401


def test_pruefpunkte_import(real, tmp_path, capsys):
    f = tmp_path / "pp.yaml"
    f.write_text('- {kuerzel: P1, frage: "Wer hält wie viel?", blockiert: Aufstellung}\n'
                 '- kuerzel: P2\n  frage: Wo?\n'
                 '- {kuerzel: P3, frage: "Wem?", antwort: "dem Vater", erledigt: true}\n', encoding="utf-8")
    assert cli.main(["pruefpunkte-import", str(f)]) == 0
    assert cli.main(["pruefpunkte-import", str(f)]) == 0
    assert "0 Prüfpunkte angelegt, 3 schon vorhanden" in capsys.readouterr().out
    with DB.session(real) as con:
        p = {r["kuerzel"]: r for r in con.execute("SELECT * FROM pruefpunkt")}
    assert p["P3"]["antwort"] == "dem Vater" and p["P3"]["erledigt_am"] and not p["P1"]["erledigt_am"]
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    g = tmp_path / "repo" / "pp.yaml"
    g.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit, match="Git-Repo"):
        cli.main(["pruefpunkte-import", str(g)])
