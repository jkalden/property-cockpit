"""A person's income overview, the mail-to-ledger import and the export package for a tax adviser."""
from __future__ import annotations

import io
import zipfile

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient
from test_buecher import beleg, zahlung
from test_erklaerungen import _alles_angegeben

from cockpit import auth, exportpaket
from cockpit import buecher as B
from cockpit import db as DB
from cockpit import erklaerungen as E
from cockpit import mailledger as ML
from cockpit import stammdaten as S
from cockpit.app import create_app
from cockpit.samples import load_into


def ml_csv(rows: list[dict], de: bool = False) -> bytes:
    """A file in the shape of mail-to-ledger's books/export.py (invented values)."""
    d = ";" if de else ","
    lines = [d.join(ML.COLUMNS)]
    for r in rows:
        vals = {c: "" for c in ML.COLUMNS}
        vals.update(r)
        if de:
            vals = {k: (v.replace(".", ",") if k in ("eur_signed", "eur_used") else v) for k, v in vals.items()}
        lines.append(d.join(vals[c] for c in ML.COLUMNS))
    data = ("\r\n".join(lines) + "\r\n").encode("utf-8")
    return b"\xef\xbb\xbf" + data if de else data


ROWS = [{"paid_on": "2025-03-04", "direction": "out", "category": "evaluation_fee", "description": "'=Kauf 50K",
         "eur_signed": "-92.10", "eur_used": "92.10", "payment_id": "1", "line_id": "1"},
        {"paid_on": "2025-06-30", "direction": "in", "category": "payout", "description": "Auszahlung",
         "eur_signed": "1312.55", "eur_used": "1312.55", "payment_id": "2", "line_id": "2"}]


@pytest.fixture
def setup(demo):
    with DB.session(demo) as con:
        ids = load_into(con, demo)
    return demo, ids


def test_both_export_variants_are_read_exactly():
    for de in (False, True):
        z = ML.lesen(ml_csv(ROWS, de=de), 2025)
        assert [x["eur_cent"] for x in z] == [-9210, 131255] and z[0]["description"] == "=Kauf 50K"
    with pytest.raises(ML.MlFehler, match="Kopfzeile"):
        ML.lesen(b"paid_on,direction,amount\r\n2025-01-01,in,1\r\n", 2025)
    with pytest.raises(ML.MlFehler, match="nicht in 2025"):
        ML.lesen(ml_csv([{**ROWS[0], "paid_on": "2024-12-31"}]), 2025)
    with pytest.raises(ML.MlFehler, match="kein EUR-Betrag"):
        ML.lesen(ml_csv([{**ROWS[0], "eur_signed": ""}]), 2025)


def test_a_newer_import_replaces_the_older(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        ML.importieren(con, ids["KH"], 2025, ml_csv(ROWS), "a.csv")
        ML.importieren(con, ids["KH"], 2025, ml_csv(ROWS[1:]), "b.csv")
        s = ML.summen(con, ids["KH"], 2025)
        assert s["netto"] == 131255 and s["import"]["dateiname"] == "b.csv"
        assert con.execute("SELECT count(*) FROM ml_import WHERE ersetzt_am IS NOT NULL").fetchone()[0] == 1
        with pytest.raises(S.Invalid):
            ML.importieren(con, 9999, 2025, ml_csv(ROWS), "x.csv")


def test_person_overview_takes_shares_only_from_confirmed_worksheets(setup):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2025-11-03", 208250, "HK-RAD", "2025-11")
        B.ableiten(con)
        e, offen = E.person_uebersicht(con, ids["KH"], 2025)
        anteil = [x for x in e if x.art == "anteil"]
        assert anteil and anteil[0].cent is None and any("noch nicht bestätigt" in h.text for h in offen)
        _alles_angegeben(con, ids["GBR-HK"], ids["HK"], 2025)
        E.bestaetigen(con, E.anlage_v(con, ids["GBR-HK"], ids["HK"], 2025))
        ML.importieren(con, ids["KH"], 2025, ml_csv(ROWS), "a.csv")
        e, offen = E.person_uebersicht(con, ids["KH"], 2025)
        assert [x.cent for x in e if x.art == "anteil"] == [(208250 - 480000) // 2]
        assert any("Einkunftsart" in h.text for h in offen)
        with pytest.raises(S.Invalid):
            E.angabe_text_setzen(con, ids["KH"], 2025, "einkunftsart_handel", "", "")
        E.angabe_text_setzen(con, ids["KH"], 2025, "einkunftsart_handel", "nach Rücksprache festgelegt", "Test")
        e, offen = E.person_uebersicht(con, ids["KH"], 2025)
    handel = [x for x in e if x.art == "handel"][0]
    assert handel.cent == 122045 and "nach Rücksprache" in handel.text and not offen


def test_export_package_has_everything_and_only_files_from_the_data_folder(setup, tmp_path):
    lay, ids = setup
    with DB.session(lay) as con:
        zahlung(con, ids, "2025-11-03", 208250, "HK-RAD", "2025-11")
        bid = beleg(con, ids, "119,00", [("19", "19,00")], datum="2025-05-02", aussteller="=Dachdecker (erfunden)")
        B.zahlung_setzen(con, bid, "2025-05-09")
        (lay.root / "dokumente").mkdir(exist_ok=True)
        (lay.root / "dokumente" / "r1.pdf").write_bytes(b"%PDF-1.4 erfunden")
        did = con.execute("SELECT dokument_id FROM beleg WHERE id=?", (bid,)).fetchone()[0]
        con.execute("UPDATE dokument SET rel_pfad='dokumente/r1.pdf', dateiname='Rechnung 7.pdf' WHERE id=?", (did,))
        bid2 = beleg(con, ids, "59,50", [("19", "9,50")], datum="2025-06-02", aussteller="B (erfunden)")
        B.zahlung_setzen(con, bid2, "2025-06-03")
        draussen = tmp_path / "geheim.txt"
        draussen.write_text("nicht exportieren")
        did2 = con.execute("SELECT dokument_id FROM beleg WHERE id=?", (bid2,)).fetchone()[0]
        con.execute("UPDATE dokument SET rel_pfad=? WHERE id=?", ("../../" + draussen.name, did2))
        name, data = exportpaket.bauen(con, lay, ids["GBR-HK"], 2025)
        assert con.execute("SELECT count(*) FROM protokoll WHERE action='exportpaket'").fetchone()[0] == 1
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    assert name == "cockpit-export-GBR-HK-2025.zip"
    assert {"LIESMICH.txt", "buchungen.csv", "angaben.csv", "arbeitsblaetter.json", "ustva.json"} <= set(names)
    assert [n for n in names if n.startswith("belege/")] == [n for n in names if n.endswith("Rechnung_7.pdf")]
    csv_text = z.read("buchungen.csv").decode("utf-8-sig")
    assert "'=Dachdecker (erfunden)" in csv_text and "Zahltag" in csv_text and "-119,00" in csv_text
    lies = z.read("LIESMICH.txt").decode()
    assert "nicht verschlüsselt" in lies and "Keine Steuerberatung" in lies and "Nicht beigefügt" in lies
    assert b"nicht exportieren" not in data


def test_person_and_export_pages(setup):
    lay, ids = setup
    auth.set_passphrase(lay, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    url = f"/erklaerungen/person/{ids['KH']}/2025"
    assert "Noch kein Import für 2025" in c.get(url).text
    r = c.post(url + "/mail-to-ledger", headers=ORIGIN, files={"datei": ("falsch.csv", b"a,b\r\n1,2\r\n")})
    assert r.status_code == 422 and "Kopfzeile" in r.text
    r = c.post(url + "/mail-to-ledger", headers=ORIGIN, files={"datei": ("2025.csv", ml_csv(ROWS))},
               follow_redirects=False)
    assert r.status_code == 303
    t = c.get(r.headers["location"]).text
    assert "2 Zeilen aus mail-to-ledger eingelesen" in t and "1.220,45 €" in t
    assert c.post(url + "/einkunftsart", headers=ORIGIN, data={"text": "x"}).status_code == 422
    assert "Einkünfte im Überblick" in c.get("/erklaerungen?jahr=2025").text
    r = c.post(f"/erklaerungen/export/{ids['KH']}/2025", headers=ORIGIN)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    assert "mail-to-ledger.csv" in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert c.post("/erklaerungen/export/9999/2025", headers=ORIGIN).status_code == 404
