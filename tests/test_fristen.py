"""Deadlines computed from rules, the § 108 Abs. 3 AO shift, owner decisions, calendar feed, runs and the hook."""
from __future__ import annotations

import re
import time
from datetime import date

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth, feiertage, fristen, jobs, secretstore
from cockpit import db as DB
from cockpit import stammdaten as S
from cockpit.app import create_app
from cockpit.samples import load_into

SECRET = "w" * 40  # gitleaks:allow (an invented test value)


# ── holidays and the shift ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("jahr,ostern", [(2026, date(2026, 4, 5)), (2027, date(2027, 3, 28)), (2024, date(2024, 3, 31))])
def test_easter(jahr, ostern):
    assert feiertage.ostersonntag(jahr) == ostern


def test_state_holidays():
    assert date(2026, 10, 31) in feiertage.feiertage(2026, "HH")
    assert date(2026, 10, 31) not in feiertage.feiertage(2026, "unklar")
    assert feiertage.feiertage(2026, "NI")[date(2026, 5, 14)] == "Christi Himmelfahrt"


@pytest.mark.parametrize("d,land,ergebnis", [
    (date(2027, 7, 31), "HH", date(2027, 8, 2)),       # Saturday -> Monday
    (date(2026, 5, 10), "NI", date(2026, 5, 11)),      # Sunday -> Monday
    (date(2026, 4, 3), "SH", date(2026, 4, 7)),        # Good Friday -> Tuesday after Easter Monday
    (date(2028, 10, 31), "HH", date(2028, 11, 1)),     # Reformationstag in the north
    (date(2028, 10, 31), "unklar", date(2028, 10, 31)),
])
def test_next_working_day(d, land, ergebnis):
    assert feiertage.naechster_werktag(d, land) == ergebnis


# ── deadlines from the demo family's tax accounts ──────────────────────────────────────────────────────────────────

@pytest.fixture
def con(demo):
    with DB.session(demo) as c:
        load_into(c, demo)
        c.execute("UPDATE steuerkonto SET land='HH'")
        yield c


def _by_key(con, von, bis):
    return {f.schluessel: f for f in fristen.berechnen(con, von, bis)}


# The official due dates of the Minijob-Zentrale for commercial minijobs (minijob-zentrale.de, Fälligkeitstermine,
# read 2026-12-15): per month the day the Beitragsnachweis is due (by 24:00) and the payment day.
MINIJOB_AMTLICH = {
    2026: [(25, 28), (22, 25), (24, 27), (23, 28), (21, 27), (23, 26), (26, 29), (24, 27), (23, 28), (25, 28),
           (23, 26), (21, 28)],
    2027: [(24, 27), (21, 24), (22, 25), (25, 28), (23, 26), (23, 28), (25, 28), (24, 27), (23, 28), (24, 27),
           (23, 26), (22, 28)],
}


def test_minijob_dates_match_the_official_table(con):
    sk = con.execute("SELECT s.id FROM steuerkonto s JOIN rechtstraeger r ON r.id=s.rechtstraeger_id "
                     "WHERE r.kuerzel='NUF'").fetchone()[0]
    con.execute("UPDATE steuerkonto SET steuerarten='USt, KSt, GewSt, Minijob' WHERE id=?", (sk,))
    f = _by_key(con, date(2026, 1, 1), date(2027, 12, 31))
    for jahr, monate in MINIJOB_AMTLICH.items():
        for monat, (nachweis, zahlung) in enumerate(monate, start=1):
            key = f"minijob:{sk}:{jahr}-{monat:02d}"
            assert f[f"{key}:nachweis"].datum == date(jahr, monat, nachweis), key
            assert f[f"{key}:zahlung"].datum == date(jahr, monat, zahlung), key
    assert f[f"minijob:{sk}:2026:jahr"].datum == date(2027, 2, 15)
    assert f[f"minijob:{sk}:2026:uv"].datum == date(2027, 2, 16)
    assert not any(k.startswith(f"jahr:{sk}:minijob") for k in f)       # no annual "return" for the minijob
    assert "Pauschsteuer" in f[f"minijob:{sk}:2027-01:nachweis"].hinweis


def test_monthly_vat_with_permanent_extension(con):
    # GBR-HK (steuerkonto 2): monthly, Dauerfristverlängerung
    f = _by_key(con, date(2026, 12, 1), date(2027, 3, 31))
    nov = f["ustva:2:2026-11"]
    assert nov.datum_gesetzlich == date(2027, 1, 10) and nov.datum == date(2027, 1, 11)   # Sunday -> Monday
    assert nov.zieltermin == date(2026, 12, 31)        # the 3rd is a Sunday, the 1st a holiday -> 31 December
    assert "§ 18 Abs. 1 UStG" in nov.rechtsquelle and "UStDV" in nov.rechtsquelle
    assert f["svz:2:2027"].datum == date(2027, 2, 10)


def test_without_extension_and_quarterly(con):
    S.update(con, "steuerkonto", 2, {"dauerfrist": "nein"})
    f = _by_key(con, date(2026, 12, 1), date(2026, 12, 31))
    assert f["ustva:2:2026-11"].datum == date(2026, 12, 10) and f["ustva:2:2026-11"].zieltermin == date(2026, 12, 3)
    assert not [k for k in f if k.startswith("svz:")]
    S.update(con, "steuerkonto", 2, {"ust_zeitraum": "quartal"})
    f = _by_key(con, date(2027, 1, 1), date(2027, 1, 31))
    assert f["ustva:2:2026-10"].titel.startswith("UStVA Q4/2026") and f["ustva:2:2026-10"].datum == date(2027, 1, 11)


def test_annual_returns_and_disclosure(con):
    f = _by_key(con, date(2027, 7, 1), date(2027, 12, 31))
    kst = f["jahr:1:kst:2026"]
    assert kst.datum_gesetzlich == date(2027, 7, 31) and kst.datum == date(2027, 8, 2)
    assert kst.titel == "Körperschaftsteuererklärung 2026 · NUF" and "§ 149 Abs. 2 AO" in kst.rechtsquelle
    assert "jahr:2:feststellung:2026" in f and "jahr:1:gewst:2026" in f
    assert f["offenlegung:3:2026"].datum == date(2027, 12, 31)     # NUF is rechtstraeger 3


def test_owner_extends_marks_done_and_drops(con):
    _set_start(con, "2026-12-01")                                   # the extended deadline shows despite the start
    key = "jahr:1:kst:2025"
    with pytest.raises(S.Invalid, match="grund"):
        fristen.setzen(con, key, "offen", verschoben_auf="2026-12-18")
    fristen.setzen(con, key, "offen", "Fristverlängerung laut Schreiben (erfunden)", "18.12.2026")
    f = _by_key(con, date(2026, 7, 1), date(2026, 8, 31))[key]
    assert f.datum == date(2026, 12, 18) and f.verschoben and "Fristverlängerung" in f.verschiebung
    k = fristen.kalender(con, date(2026, 12, 1), date(2026, 12, 31), heute=date(2026, 12, 1))
    assert any(e.frist and e.frist.schluessel == key for e in k)
    fristen.setzen(con, key, "erledigt")
    k = fristen.kalender(con, date(2026, 12, 1), date(2026, 12, 31), heute=date(2026, 12, 1), offen_nur=True)
    assert not any(e.frist and e.frist.schluessel == key for e in k)
    with pytest.raises(S.Invalid):
        fristen.setzen(con, "ustva:2:2026-11", "entfallen")         # needs a reason


def _set_start(con, iso):
    con.execute("INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES ('fristen_ab', ?, 'x')",
                (f'"{iso}"',))


def test_deadlines_before_tracking_are_not_overdue(con):
    _set_start(con, "2026-12-01")
    k = fristen.kalender(con, date(2026, 12, 1), date(2026, 12, 31), heute=date(2026, 12, 1))
    assert not [e for e in k if e.ueberfaellig]                    # the cockpit cannot know they were missed
    k = fristen.kalender(con, date(2026, 12, 1), date(2026, 12, 31), heute=date(2026, 12, 1), vor_start=True)
    assert [e for e in k if e.ueberfaellig]                        # shown on request, to enter an extension


def test_overdue_after_tracking_started(con):
    _set_start(con, "2025-01-01")
    k = fristen.kalender(con, date(2026, 12, 1), date(2026, 12, 31), heute=date(2026, 12, 1))
    over = [e for e in k if e.ueberfaellig]
    assert over and all(e.frist.status == "offen" for e in over)


def test_lease_dates(con):
    from cockpit import vertraege as V
    vid = V.create(con, {"kuerzel": "M1", "beginn": "2024-01-01", "ende": "2027-06-30"}, ["1"],
                   bedingung={"nettomiete": "1000"})
    V.add_bedingung(con, vid, {"gueltig_ab": "2027-01-01", "nettomiete": "1050"})
    f = _by_key(con, date(2026, 12, 1), date(2027, 12, 31))
    assert f[f"vertragsende:{vid}"].art == "info" and f[f"vertragsende:{vid}"].datum == date(2027, 6, 30)
    assert any(k.startswith("mietstufe:") for k in f)


def test_hints(con):
    S.update(con, "steuerkonto", 1, {"steuerarten": "irgendwas"})
    con.execute("UPDATE steuerkonto SET land='unklar' WHERE id=2")
    texts = [h.text for h in fristen.hinweise(con)]
    assert "NUF: Steuerarten unklar, daher keine Steuerfristen berechnet" in texts
    assert any("Land des Finanzamts unklar" in t for t in texts)


def test_ics(con):
    body = fristen.ics(fristen.kalender(con, date(2026, 12, 1), date(2027, 2, 28)), "20261202T000000Z")
    assert body.startswith("BEGIN:VCALENDAR\r\n") and body.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20270111" in body and "SUMMARY:UStVA 11/2026 · GBR-HK" in body
    assert "€" not in body


# ── runs ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_runs_and_overdue_status(demo, tmp_path, monkeypatch):
    with DB.session(demo) as c:
        assert all(j["ueberfaellig"] for j in jobs.status(c))       # never run
    assert jobs.run(demo, "fristen", "knopf")["ok"]
    r = jobs.run(demo, "backup", "knopf")
    assert not r["ok"] and "COCKPIT_BACKUP_DIR" in r["fehler"]
    monkeypatch.setenv("COCKPIT_BACKUP_DIR", str(tmp_path / "b"))
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "eine lange backup passphrase")
    assert jobs.run(demo, "backup", "knopf")["ok"]
    with DB.session(demo) as c:
        st = {j["name"]: j for j in jobs.status(c)}
    assert not st["fristen"]["ueberfaellig"] and not st["backup"]["ueberfaellig"]


# ── pages, feed and hook ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(demo):
    with DB.session(demo) as c:
        load_into(c, demo)
    auth.set_passphrase(demo, PASS)
    cl = TestClient(create_app())
    cl.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    return cl


def post(c, url, data=None, headers=None):
    return c.post(url, data=data or {}, headers=headers or ORIGIN, follow_redirects=False)


def test_pages(client):
    for url in ("/", "/kalender", "/kalender?tage=400", "/aufgaben", "/betrieb", "/neu/termin", "/neu/aufgabe",
                "/pruefliste"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "<script" not in r.text
    assert "überfällig" in client.get("/").text                    # no run has happened yet
    assert "Feststellungserklärung" in client.get("/kalender?tage=400").text
    assert "Vor Beginn der Verfolgung" in client.get("/kalender?vorher=1").text
    assert post(client, "/betrieb/fristen-ab", {"fristen_ab": "kein Datum"}).status_code == 422
    assert post(client, "/betrieb/fristen-ab", {"fristen_ab": "01.01.2026"}).status_code == 303
    assert 'value="2026-01-01"' in client.get("/betrieb").text


def test_task_flow(client):
    assert post(client, "/aufgaben", {"titel": ""}).status_code == 422
    assert post(client, "/aufgaben", {"titel": "Angebote Dach einholen", "faellig_am": "2026-12-20"}).status_code == 303
    assert "Angebote Dach einholen" in client.get("/aufgaben").text
    assert post(client, "/aufgabe/1/erledigt").status_code == 303
    assert "erledigt" in client.get("/aufgaben").text


def test_deadline_action_through_the_page(client):
    r = post(client, "/fristen/aktion", {"schluessel": "ustva:2:2026-11", "status": "entfallen", "grund": ""})
    assert r.status_code == 422
    assert post(client, "/fristen/aktion", {"schluessel": "ustva:2:2026-11", "status": "erledigt"}).status_code == 303


def test_run_button(client):
    r = post(client, "/betrieb/ablauf/fristen")
    assert r.status_code == 303                                     # a reload must not start the run again
    assert "Einträge in den nächsten 14 Tagen" in client.get(r.headers["location"]).text
    assert post(client, "/betrieb/ablauf/unbekannt").status_code == 404


def test_calendar_subscription(client):
    assert client.get("/kalender/abo/irgendwas.ics").status_code == 404
    t = post(client, "/betrieb/kalender-abo").text
    url = re.search(r"(/kalender/abo/[A-Za-z0-9_-]+\.ics)", t).group(1)
    anon = TestClient(client.app)                                   # no session cookie
    r = anon.get(url)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert anon.post(url, headers=ORIGIN).status_code == 405
    post(client, "/betrieb/kalender-abo")                           # a new address revokes the old one
    assert anon.get(url).status_code == 404


def _hook(c, name, ts=None, secret=SECRET, sig=None, host=None):
    ts = str(int(time.time())) if ts is None else ts
    headers = {"X-Cockpit-Timestamp": ts, "X-Cockpit-Signature": sig or jobs.signature(secret, ts, name)}
    if host:
        headers["Host"] = host
    return c.post(f"/api/hooks/job/{name}", headers=headers)


def test_hook(client, demo, monkeypatch):
    anon = TestClient(client.app)
    assert _hook(anon, "fristen").status_code == 404                # no secret configured: the hook does not exist
    secretstore.put(secretstore.WEBHOOK_SECRET, SECRET)
    r = _hook(anon, "fristen")
    assert r.status_code == 200 and r.json()["ok"]
    with DB.session(demo) as c:
        assert c.execute("SELECT ausloeser FROM job_lauf ORDER BY id DESC").fetchone()[0] == "n8n"
    assert _hook(anon, "fristen", ts=str(int(time.time()) - 600)).status_code == 401
    assert _hook(anon, "fristen", secret="x" * 40).status_code == 401
    ts = str(int(time.time()) - 30)                                  # a timestamp not used above
    sig = jobs.signature(SECRET, ts, "fristen")
    assert _hook(anon, "fristen", ts=ts, sig=sig).status_code == 200
    assert _hook(anon, "fristen", ts=ts, sig=sig).status_code == 409   # replay
    assert _hook(anon, "unbekannt").status_code == 404
    assert anon.get("/api/hooks/job/fristen").status_code == 405


def test_hook_host_needs_listing(client, monkeypatch):
    secretstore.put(secretstore.WEBHOOK_SECRET, SECRET)
    assert _hook(TestClient(client.app), "fristen", host="host.docker.internal:8040").status_code == 421
    monkeypatch.setenv("COCKPIT_WEBHOOK_HOSTS", "host.docker.internal")
    app = create_app()
    assert _hook(TestClient(app), "fristen", host="host.docker.internal:8040").status_code == 200
    # the extra host is accepted for the hooks and the watchdog's /healthz only, not for the pages
    assert TestClient(app).get("/login", headers={"Host": "host.docker.internal"}).status_code == 421
    assert TestClient(app).get("/healthz", headers={"Host": "host.docker.internal"}).status_code == 200


def test_zieltag_setting(client, demo):
    assert post(client, "/betrieb/zieltag", {"zieltag": "12"}).status_code == 422
    assert post(client, "/betrieb/zieltag", {"zieltag": "5"}).status_code == 303
    with DB.session(demo) as c:
        c.execute("UPDATE steuerkonto SET land='HH', dauerfrist='nein'")
        f = _by_key(c, date(2026, 12, 1), date(2026, 12, 31))
    assert f["ustva:2:2026-11"].zieltermin == date(2026, 12, 4)     # the 5th is a Saturday -> Friday
