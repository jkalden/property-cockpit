"""Rent control: targets, CSV import without a guessed format, proposals only when clear, confirmations, the
yes/no question, and the pages."""
from __future__ import annotations

from datetime import date

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth
from cockpit import csvimport as C
from cockpit import db as DB
from cockpit import mieten as M
from cockpit import stammdaten as S
from cockpit import vertraege as V
from cockpit.app import create_app
from cockpit.samples import kontoauszug_demo, load_into

HEUTE = date(2026, 12, 2)


class _Con:
    def __init__(self, c, ids):
        self._c, self.ids = c, ids

    def __getattr__(self, name):
        return getattr(self._c, name)


@pytest.fixture
def con(demo):
    with DB.session(demo) as c:
        ids = load_into(c, demo)
        c.execute("INSERT INTO settings(key, value_json, updated_at) VALUES ('mieten_ab', '\"2026-09\"', 'x')")
        yield _Con(c, ids)


def _import(con, data=None):
    data = data or kontoauszug_demo.build(HEUTE)
    konto = con.ids["konto:Mietkonto Hafenkante"]
    rows = C.rows_of(C.decode(data)[0], ";")
    p = C.Profil(**kontoauszug_demo.PROFIL, trennzeichen=";", kodierung="cp1252")
    p.kopf = C.kopf(rows[p.kopfzeile])
    C.save_profil(con, konto, p)
    return C.importieren(con, konto, C.parse(rows, p), "demo.csv", C.sha256(data))


def _vid(con, k):
    return con.ids["vertrag:" + k]


def _status(con, k, monat):
    return M.zelle(con, V.get(con, _vid(con, k)), monat, HEUTE)


# ── targets ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_targets(con):
    assert M.soll(con, _vid(con, "HK-RAD"), "2026-11").betrag_cent == 208250       # (1500 + 250) * 1.19
    assert M.soll(con, _vid(con, "HK-LAGER"), "2026-11").betrag_cent == 285600
    assert M.soll(con, _vid(con, "HK-WHG"), "2026-11").betrag_cent == 90000        # no VAT on a flat
    vid = V.create(con, {"kuerzel": "X", "beginn": "2026-01-01"}, [], bedingung={"nettomiete": "100", "ust": "ja"})
    s = M.soll(con, vid, "2026-11")
    assert not s.klar and "Nebenkosten unklar" in s.grund


def test_months_before_tracking_are_not_judged(con):
    assert _status(con, "HK-RAD", "2026-08").status == "ausserhalb"
    assert _status(con, "HK-RAD", "2026-09").status == "offen"
    assert _status(con, "HK-RAD", "2026-12").status == "nicht_faellig"               # due on the 3rd


# ── CSV ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_parse_the_invented_bank_file():
    data = kontoauszug_demo.build(HEUTE)
    text, enc = C.decode(data)
    assert enc == "cp1252" and C.sniff(text) == ";"
    rows = C.rows_of(text, ";")
    assert C.guess_header(rows) == 3 and C.decimal_guess(rows, 3) == ","
    erg = C.parse(rows, C.Profil(**kontoauszug_demo.PROFIL))
    assert len(erg.zeilen) == 11 and len(erg.fehler) == 1                             # the closing balance line
    assert min(z.betrag_cent for z in erg.zeilen) == -119000
    assert any(z.gegenseite == "Speichenwerk Fahrräder (erfunden)" for z in erg.zeilen)


@pytest.mark.parametrize("raw,dez,cent", [("1.234,56", ",", 123456), ("-47,11", ",", -4711), ("47,11-", ",", -4711),
                                          ("1234.5", ".", 123450), ("2.082,50 €", ",", 208250)])
def test_amounts(raw, dez, cent):
    assert C.parse_betrag(raw, dez) == cent


@pytest.mark.parametrize("raw", ["", "abc", "1,2,3", "12,345"])
def test_bad_amounts(raw):
    with pytest.raises(ValueError):
        C.parse_betrag(raw, ",")


def test_dates():
    assert C.parse_datum("02.11.2026", "dmy") == "2026-11-02" and C.parse_datum("02.11.26", "dmy2") == "2026-11-02"
    with pytest.raises(ValueError):
        C.parse_datum("31.02.2026", "dmy")


def test_import_twice_adds_nothing(con):
    assert _import(con) == {"neu": 11, "doppelt": 0, "fehler": 1}
    assert _import(con) == {"neu": 0, "doppelt": 11, "fehler": 1}


def test_identical_lines_in_one_file_are_both_kept(con):
    head = "Buchungstag;Wertstellung;Auftraggeber / Empfänger;IBAN;Verwendungszweck;Betrag (EUR)\r\n"
    line = "01.11.2026;01.11.2026;Jemand (erfunden);XX99;Miete;100,00\r\n"
    data = ("a;;;;;\r\nb;;;;;\r\n;;;;;\r\n" + head + line + line).encode("cp1252")
    assert _import(con, data)["neu"] == 2


def test_mapping_form_needs_date_and_amount():
    rows = [["Datum", "Text", "Wert"], ["01.01.2026", "x", "1,00"]]
    with pytest.raises(S.Invalid) as e:
        C.profil_from_form({"kopfzeile": "0", "datumsformat": "dmy", "dezimal": ","}, rows, ";", "utf-8-sig")
    assert set(e.value.errors) == {"datum", "betrag"}
    p = C.profil_from_form({"kopfzeile": "0", "datum": "0", "betrag": "2", "datumsformat": "dmy", "dezimal": ","},
                           rows, ";", "utf-8-sig")
    assert C.parse(rows, p).zeilen[0].betrag_cent == 100


# ── proposals and confirmations ────────────────────────────────────────────────────────────────────────────────────

def test_proposals_are_clear_ones_only(con):
    _import(con)
    props, warum = M.vorschlaege(con, HEUTE)
    got = sorted((p.vertrag["kuerzel"], p.monat) for p in props)
    assert got == [("HK-LAGER", "2026-09"), ("HK-LAGER", "2026-11"),       # Oct was paid in part only
                   ("HK-RAD", "2026-09"), ("HK-RAD", "2026-10"), ("HK-RAD", "2026-11"),
                   ("HK-WHG", "2026-09"), ("HK-WHG", "2026-10"), ("HK-WHG", "2026-11")]
    lager_nov = [p for p in props if p.vertrag["kuerzel"] == "HK-LAGER" and p.monat == "2026-11"][0]
    assert "laut Verwendungszweck" in lager_nov.grund
    assert len(M.offene_umsaetze(con)) == 10                 # 9 rents + the refund; outgoing lines are not listed
    assert not con.execute("SELECT count(*) FROM zuordnung").fetchone()[0]   # nothing counts before confirmation


def test_confirm_partial_and_learned_iban(con):
    _import(con)
    for p in M.vorschlaege(con, HEUTE)[0]:
        M.zuordnen(con, p.umsatz["id"], p.vertrag["id"], p.monat, p.betrag_cent, quelle="regel")
    assert _status(con, "HK-RAD", "2026-10").status == "bezahlt"
    assert _status(con, "HK-LAGER", "2026-10").status == "offen"
    partial = [u for u in M.offene_umsaetze(con) if u["betrag_cent"] == 200000][0]
    with pytest.raises(S.Invalid):
        M.zuordnen(con, partial["id"], _vid(con, "HK-LAGER"), "2026-10", "2.500,00")   # more than the line
    M.zuordnen(con, partial["id"], _vid(con, "HK-LAGER"), "2026-10", "2.000,00")
    z = _status(con, "HK-LAGER", "2026-10")
    assert z.status == "teilweise" and z.differenz_cent == 85600
    assert "HK-LAGER: Miete 2026-10 nur teilweise (856,00 € fehlen)" in [h.text for h in M.hinweise(con, HEUTE)]
    # a later payment from the same IBAN under another name is recognised by the IBAN
    con.execute("INSERT INTO umsatz(konto_id, buchungstag, betrag_cent, gegenseite, gegen_iban, zweck, hash, created_at)"
                " VALUES (?, '2026-12-01', 208250, 'SPW GmbH', 'XX110000000000000001', 'Dezember', 'h1', 'x')",
                (con.ids["konto:Mietkonto Hafenkante"],))
    props, _ = M.vorschlaege(con, HEUTE)
    assert [(p.vertrag["kuerzel"], p.monat, p.grund.split(",")[0]) for p in props] == [
        ("HK-RAD", "2026-12", "bekannte IBAN des Mieters")]


def test_hints_do_not_call_proposed_months_unpaid(con):
    _import(con)
    texts = [h.text for h in M.hinweise(con, HEUTE)]
    assert "8 Zahlung(en) warten auf deine Bestätigung" in texts
    assert "2 Zahlungseingang/-eingänge ohne Vorschlag: bitte selbst zuordnen" in texts   # partial + refund
    assert "HK-RAD: Miete 2026-10 nicht eingegangen" not in texts
    assert "HK-LAGER: Miete 2026-10 nicht eingegangen" in texts                         # really missing


def test_storno_and_not_rent(con):
    _import(con)
    p = M.vorschlaege(con, HEUTE)[0][0]
    zid = M.zuordnen(con, p.umsatz["id"], p.vertrag["id"], p.monat, p.betrag_cent, quelle="regel")
    with pytest.raises(S.Invalid):
        M.storno(con, zid, "")
    M.storno(con, zid, "falscher Monat")
    assert M.zugeordnet(con, p.umsatz["id"]) == 0
    refund = [u for u in M.offene_umsaetze(con) if u["betrag_cent"] == 4711][0]
    M.ignorieren(con, refund["id"], "Erstattung Stadtwerke")
    assert refund["id"] not in [u["id"] for u in M.offene_umsaetze(con)]
    with pytest.raises(S.Invalid):
        M.zuordnen(con, refund["id"], p.vertrag["id"], "2026-11", "47,11")


def test_not_rent_can_be_taken_back_with_a_reason(con):
    _import(con)
    uid = [u for u in M.offene_umsaetze(con) if u["betrag_cent"] == 4711][0]["id"]
    M.ignorieren(con, uid, "Erstattung Stadtwerke")
    assert [u["id"] for u in M.keine_miete(con)] == [uid]
    with pytest.raises(S.Invalid):
        M.ignorieren_zuruecknehmen(con, uid, " ")
    M.ignorieren_zuruecknehmen(con, uid, "war doch Miete")
    assert uid in [u["id"] for u in M.offene_umsaetze(con)] and M.keine_miete(con) == []
    p = con.execute("SELECT before_json, note FROM protokoll ORDER BY id DESC LIMIT 1").fetchone()
    assert "Erstattung Stadtwerke" in p["before_json"] and p["note"] == "war doch Miete"
    with pytest.raises(S.Invalid):
        M.ignorieren_zuruecknehmen(con, uid, "nochmal")
    # a line picked as the payment of a receipt belongs to that receipt
    con.execute("INSERT INTO beleg(brutto_cent, bezahlt_umsatz_id, created_at) VALUES (-4711, ?, 'x')", (uid,))
    M.ignorieren(con, uid, "Zahlung zu Beleg 1")
    with pytest.raises(S.Invalid, match="Beleg"):
        M.ignorieren_zuruecknehmen(con, uid, "x")


def test_yes_no_question_for_accounts_without_import(con):
    vid = _vid(con, "LW-PHYSIO")
    v = V.get(con, vid)
    assert M.modus(con, v) == "abfrage"
    assert M.zelle(con, v, "2026-11", HEUTE).status == "abfrage"
    assert "LW-PHYSIO: Mieteingang 2026-11 bitte bestätigen" in [h.text for h in M.hinweise(con, HEUTE)]
    M.abfrage(con, vid, "2026-11", "eingegangen")
    assert M.zelle(con, v, "2026-11", HEUTE).status == "eingegangen"
    with pytest.raises(S.Invalid):
        M.abfrage(con, vid, "2026-10", "teilweise")              # amount needed
    M.abfrage(con, vid, "2026-10", "teilweise", "1.000,00")
    z = M.zelle(con, v, "2026-10", HEUTE)
    assert z.status == "teilweise" and z.differenz_cent == 91000
    M.abfrage(con, vid, "2026-10", "zuruecksetzen")
    assert M.zelle(con, v, "2026-10", HEUTE).status == "abfrage"


@pytest.mark.parametrize("zweck,monat", [("Miete 11/2026", "2026-11"), ("Miete 1.2027", "2027-01"),
                                         ("Miete 2026-12", "2026-12"), ("Miete 10/2026 und 11/2026", None),
                                         ("Miete", None)])
def test_month_in_purpose(zweck, monat):
    assert M.zweck_monat(zweck) == monat


# ── pages ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(demo):
    with DB.session(demo) as c:
        ids = load_into(c, demo)
    auth.set_passphrase(demo, PASS)
    cl = TestClient(create_app())
    cl.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    cl.ids, cl.lay = ids, demo
    return cl


def _upload(cl, data, konto):
    return cl.post("/mieten/import", headers=ORIGIN, data={"konto_id": str(konto)},
                   files={"datei": ("auszug.csv", data, "text/csv")})


def test_import_flow_through_the_pages(client):
    konto = client.ids["konto:Mietkonto Hafenkante"]
    data = kontoauszug_demo.build(date.today())
    r = _upload(client, data, konto)
    assert r.status_code == 200 and "Spalten zuordnen" in r.text            # no profile yet: the owner maps
    token = r.text.split("/mieten/import/")[1].split("/")[0]
    mapping = {"konto_id": str(konto), "kopfzeile": "3", "datum": "0", "betrag": "5", "gegenseite": "2",
               "gegen_iban": "3", "zweck": "4", "datumsformat": "dmy", "dezimal": ","}
    r = client.post(f"/mieten/import/{token}/spalten", headers=ORIGIN, data={**mapping, "datum": ""})
    assert r.status_code == 422
    r = client.post(f"/mieten/import/{token}/spalten", headers=ORIGIN, data=mapping)
    assert r.status_code == 200 and "11 Buchungen gelesen" in r.text and "Kontostand" in r.text
    r = client.post(f"/mieten/import/{token}/bestaetigen", headers=ORIGIN, data={"konto_id": str(konto)},
                    follow_redirects=False)
    assert r.status_code == 303
    assert "Import: 11 neu, 0 schon vorhanden, 1 Zeile(n) nicht lesbar." in client.get(r.headers["location"]).text
    r = _upload(client, data, konto)                                       # same format: straight to the preview
    assert "Import prüfen" in r.text
    assert client.post("/mieten/import/abc/bestaetigen", headers=ORIGIN, data={"konto_id": str(konto)}).status_code == 422


def test_upload_limits(client):
    konto = client.ids["konto:Mietkonto Hafenkante"]
    assert "größer als 5 MB" in _upload(client, b"x" * (C.MAX_BYTES + 1), konto).text
    assert "leer" in _upload(client, b"   ", konto).text
    assert _upload(client, b"a;b;c", 0).status_code == 422


def test_nothing_is_pushed_into_an_untracked_or_later_month(con):
    con.execute("UPDATE settings SET value_json='\"2026-12\"' WHERE key='mieten_ab'")
    _import(con)
    assert M.vorschlaege(con, HEUTE)[0] == []        # November payments are not December rent


def test_rent_pages(client):
    konto = client.ids["konto:Mietkonto Hafenkante"]
    y, m = divmod(date.today().year * 12 + date.today().month - 1 - 3, 12)
    client.post("/betrieb/mieten-ab", headers=ORIGIN, data={"mieten_ab": f"{y:04d}-{m + 1:02d}"})
    r = _upload(client, kontoauszug_demo.build(date.today()), konto)
    token = r.text.split("/mieten/import/")[1].split("/")[0]
    client.post(f"/mieten/import/{token}/spalten", headers=ORIGIN, data={
        "konto_id": str(konto), "kopfzeile": "3", "datum": "0", "betrag": "5", "gegenseite": "2", "gegen_iban": "3",
        "zweck": "4", "datumsformat": "dmy", "dezimal": ","})
    client.post(f"/mieten/import/{token}/bestaetigen", headers=ORIGIN, data={"konto_id": str(konto)})
    for url in ("/mieten", "/mieten?monate=12", "/mieten/import", "/mieten/umsatz/1", "/betrieb", "/pruefliste"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "<script" not in r.text
    r = client.post("/mieten/vorschlaege-alle", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/mieten?bestaetigt=8"
    assert "8 Zuordnung(en) bestätigt." in client.get(r.headers["location"]).text
    with DB.session(client.lay) as c:
        uid = M.offene_umsaetze(c)[0]["id"]
    client.post(f"/mieten/umsatz/{uid}/ignorieren", headers=ORIGIN, data={"grund": "Kaution"})
    assert f'href="/mieten/umsatz/{uid}"' in client.get("/mieten").text          # still reachable, to take it back
    zurueck = f"/mieten/umsatz/{uid}/ignorieren-zurueck"
    assert zurueck in client.get(f"/mieten/umsatz/{uid}").text
    assert client.post(zurueck, headers=ORIGIN, data={"grund": ""}).status_code == 422
    assert client.post(zurueck, headers=ORIGIN, data={"grund": "Irrtum"}, follow_redirects=False).status_code == 303
    r = client.post("/mieten/abfrage", headers=ORIGIN, follow_redirects=False,
                    data={"vertrag_id": str(client.ids["vertrag:LW-PHYSIO"]), "monat": "2026-11",
                          "status": "eingegangen"})
    assert r.status_code == 303
    assert client.post("/betrieb/mieten-ab", headers=ORIGIN, data={"mieten_ab": "2026-13"}).status_code == 422
    assert client.post("/betrieb/mieten-ab", headers=ORIGIN, data={"mieten_ab": "2026-06"},
                       follow_redirects=False).status_code == 303
