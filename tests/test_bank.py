"""Bank downloads: read only, TAN step in memory, no doubles with CSV imports, nothing secret kept."""
from __future__ import annotations

import sys
import types
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import auth, bank, jobs, secretstore
from cockpit import bank_fints as BF
from cockpit import csvimport as C
from cockpit import db as DB
from cockpit import stammdaten as S
from cockpit.app import create_app
from cockpit.bank import Abholung, KontoDaten, TanAnfrage
from cockpit.samples import load_into

HEUTE = date(2026, 12, 2)
IBAN = "XX66 0000 0000 0000 0066"
PRIVAT = "XX77000000000000000077"
PIN = "54321"                       # gitleaks:allow (an invented test value)


def u(tag, betrag, wer="Mieter (erfunden)", zweck="Miete"):
    return {"buchungstag": tag, "betrag": Decimal(betrag), "waehrung": "EUR", "gegenseite": wer, "gegen_iban": "",
            "zweck": zweck}


class FakeBank:
    """A download that asks for the given approvals, then returns the given lines for the business account."""

    def __init__(self, umsaetze=(), anfragen=(), fehler=None):
        self.umsaetze, self.anfragen, self.fehler = list(umsaetze), list(anfragen), fehler
        self.antworten, self.aufrufe, self.geschlossen = [], [], False

    def __call__(self, z, pin, produkt, client_daten, von, bis, ibans):
        self.aufrufe.append({"pin": pin, "von": von, "bis": bis, "ibans": ibans, "client_daten": client_daten})
        try:
            for a in self.anfragen:
                self.antworten.append((yield a))
            if self.fehler:
                raise self.fehler
            konten = [KontoDaten(bank.iban_norm(IBAN), Decimal("1234.56"), bis.isoformat(), self.umsaetze)
                      if bank.iban_norm(IBAN) in ibans else KontoDaten(bank.iban_norm(IBAN)), KontoDaten(PRIVAT)]
            return Abholung(konten, b"client-v1")
        except GeneratorExit:
            self.geschlossen = True
            raise


@pytest.fixture
def setup(demo):
    """Sample data only goes into demo folders; a bank handed in as `fabrik` is used as is, also in a demo folder."""
    with DB.session(demo) as con:
        load_into(con, demo)
        bank.zugang_setzen(con, bank.Zugang(name="testbank", bank="Testbank", blz="12345678",
                                            server="https://fints.testbank.example/", benutzer="nutzer1"))
    secretstore.put(secretstore.BANK_PIN, PIN, scope="testbank")
    secretstore.put(secretstore.FINTS_PRODUKT, "PRODUKT-ID-TEST")
    return demo


def konto(con) -> int:
    return con.execute("SELECT id FROM konto WHERE bezeichnung='Geschäftskonto NUF'").fetchone()[0]


def umsaetze(lay):
    with DB.session(lay) as con:
        return [dict(r) for r in con.execute("SELECT * FROM umsatz WHERE konto_id=? ORDER BY buchungstag, id",
                                             (konto(con),))]


def test_download_stores_lines_and_balance_of_known_accounts_only(setup):
    fb = FakeBank([u(date(2026, 11, 3), "900.00"), u(date(2026, 11, 5), "-119.00", "Dachdecker (erfunden)")])
    s = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE)
    assert s.fertig and s.ergebnis["neu"] == 2 and s.ergebnis["unbekannt"] == [PRIVAT]
    assert fb.aufrufe[0]["pin"] == PIN and fb.aufrufe[0]["ibans"] == {bank.iban_norm(IBAN)}
    assert fb.aufrufe[0]["von"] == HEUTE - timedelta(days=89)
    assert [r["betrag_cent"] for r in umsaetze(setup)] == [90000, -11900]
    with DB.session(setup) as con:
        st = bank.status(con, HEUTE)[0]
        assert st["konten"][0]["saldo_cent"] == 123456 and st["letzter_ok"] and st["pin"]
        assert con.execute("SELECT client_daten FROM bank_zugang").fetchone()[0] == b"client-v1"
    # the next download starts ten days before the last one ended and hands back the cached bank data
    fb2 = FakeBank([u(date(2026, 11, 3), "900.00")])
    bank.starten(setup, "testbank", fabrik=fb2, heute=HEUTE + timedelta(days=3))
    assert fb2.aufrufe[0]["von"] == HEUTE - timedelta(days=10) and fb2.aufrufe[0]["client_daten"] == b"client-v1"


def test_csv_and_bank_of_the_same_days_do_not_double(setup):
    z = [C.Zeile(1, "2026-11-03", 90000, "MIETER ERFUNDEN", "", "MIETE NOV"),
         C.Zeile(2, "2026-11-03", 90000, "MIETER ERFUNDEN", "", "MIETE NOV 2")]       # two equal payments
    with DB.session(setup) as con:
        assert C.einfuegen(con, konto(con), z, "auszug.csv", "x")["neu"] == 2
    fb = FakeBank([u(date(2026, 11, 3), "900.00", zweck="Miete November"), u(date(2026, 11, 3), "900.00"),
                   u(date(2026, 11, 3), "900.00"), u(date(2026, 11, 4), "12.00")])
    res = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE).ergebnis
    assert (res["neu"], res["doppelt"]) == (2, 2)                     # the third payment of the day and the 4th
    assert len(umsaetze(setup)) == 4
    assert bank.starten(setup, "testbank", fabrik=FakeBank(fb.umsaetze), heute=HEUTE).ergebnis["neu"] == 0


def test_decoupled_approval_pauses_in_memory_and_resumes(setup):
    fb = FakeBank([u(date(2026, 11, 3), "900.00")], [TanAnfrage("Bitte in der App freigeben", decoupled=True),
                                                    TanAnfrage("Noch nicht freigegeben", decoupled=True)])
    s = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE)
    assert not s.fertig and s.anfrage.decoupled and bank.offen(s.vorgang)
    with DB.session(setup) as con:
        assert any("möchte eine Freigabe" in h for h in bank.hinweise(con, HEUTE))
    s2 = bank.weiter(setup, s.vorgang, None)
    assert not s2.fertig and s2.anfrage.text == "Noch nicht freigegeben" and bank.offen(s.vorgang) is None
    s3 = bank.weiter(setup, s2.vorgang, None)
    assert s3.fertig and fb.antworten == [None, None]
    with DB.session(setup) as con:
        st = bank.status(con, HEUTE)[0]
        assert st["letzte_freigabe"] and st["tan_noetig_seit"] is None
        assert not bank.hinweise(con, HEUTE)


def test_a_typed_tan_is_checked_passed_on_and_never_kept(setup):
    fb = FakeBank([u(date(2026, 11, 3), "900.00")], [TanAnfrage("TAN eingeben", decoupled=False)])
    s = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE)
    with pytest.raises(bank.BankFehler, match="sieht nicht aus"):
        bank.weiter(setup, s.vorgang, "12 34;--")
    assert bank.offen(s.vorgang) is not None                          # still waiting after a typing error
    assert bank.weiter(setup, s.vorgang, " 987654 ").fertig
    assert fb.antworten == ["987654"]
    with DB.session(setup) as con:
        dump = "\n".join(str(tuple(r)) for t in ("settings", "bank_zugang", "bank_abruf", "umsatz", "umsatz_import",
                                                 "protokoll") for r in con.execute(f"SELECT * FROM {t}"))
    assert "987654" not in dump and PIN not in dump


def test_the_scheduled_run_never_waits_for_a_tan(setup):
    fb = FakeBank(anfragen=[TanAnfrage("Freigabe", decoupled=True)])
    s = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE, mit_tan=False)
    assert not s.fertig and s.vorgang == "" and fb.geschlossen
    with DB.session(setup) as con:
        assert bank.status(con, HEUTE)[0]["tan_noetig_seit"]


def test_the_scheduled_run_fails_on_every_abort_but_not_on_a_waiting_tan(setup, monkeypatch):
    monkeypatch.setattr(bank, "_fabrik", lambda lay, f: FakeBank(fehler=bank.BankFehler("Bitte ein TAN-Verfahren "
                                                                                        "wählen; angeboten: 920")))
    with pytest.raises(bank.BankFehler, match="TAN-Verfahren"):
        bank.job(setup)
    monkeypatch.setattr(bank, "_fabrik", lambda lay, f: FakeBank(anfragen=[TanAnfrage("x", decoupled=True)]))
    assert "Freigabe nötig" in bank.job(setup)


def test_a_paused_download_expires_and_ends_the_dialog(setup):
    fb = FakeBank(anfragen=[TanAnfrage("Freigabe", decoupled=True)])
    s = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE)
    bank._aufraeumen(jetzt=bank._VORGAENGE[s.vorgang].start + bank.VORGANG_SEKUNDEN + 1)
    assert fb.geschlossen and bank.offen(s.vorgang) is None
    with pytest.raises(bank.BankFehler, match="abgelaufen"):
        bank.weiter(setup, s.vorgang, None)


def test_errors_are_noted_without_the_pin(setup):
    fb = FakeBank(fehler=RuntimeError(f"Dialog abgelehnt für PIN {PIN}"))
    with pytest.raises(bank.BankFehler) as ei:
        bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE)
    assert PIN not in str(ei.value)
    with DB.session(setup) as con:
        err = bank.status(con, HEUTE)[0]["letzter_fehler"]
        assert "Dialog abgelehnt" in err and PIN not in err
        assert any("fehlgeschlagen" in h for h in bank.hinweise(con, HEUTE))


def test_no_pin_no_download(setup, keyring_store):
    keyring_store.pop(("cockpit", "bank_pin-testbank"))
    with pytest.raises(bank.BankFehler, match="keine PIN"):
        bank.starten(setup, "testbank", fabrik=FakeBank(), heute=HEUTE)


def test_reminder_before_the_approval_runs_out(setup):
    with DB.session(setup) as con, DB.tx(con):
        alt = datetime(2026, 9, 11, 10, tzinfo=timezone.utc).isoformat()          # 82 days before HEUTE
        con.execute("UPDATE bank_zugang SET letzte_freigabe=?", (alt,))
    with DB.session(setup) as con:
        assert any("läuft in 8 Tagen ab" in h for h in bank.hinweise(con, HEUTE))
        assert not bank.hinweise(con, date(2026, 11, 1))


def test_lines_without_date_amount_or_euro_are_refused_not_guessed():
    assert isinstance(bank.zeile_aus(u(date(2026, 11, 3), "1.50"), 1), C.Zeile)
    assert bank.zeile_aus({**u(None, "1.50")}, 1) == "ohne Buchungstag"
    assert bank.zeile_aus({**u(date(2026, 11, 3), "1.50"), "waehrung": "USD"}, 1) == "Währung USD"
    assert bank.zeile_aus({**u(date(2026, 11, 3), "1"), "betrag": None}, 1) == "ohne lesbaren Betrag"
    assert "Nachkommastellen" in bank.zeile_aus(u(date(2026, 11, 3), "1.005"), 1)


def test_unreadable_lines_are_counted(setup):
    fb = FakeBank([u(date(2026, 11, 3), "900.00"), {**u(date(2026, 11, 4), "5"), "waehrung": "CHF"}])
    res = bank.starten(setup, "testbank", fabrik=fb, heute=HEUTE).ergebnis
    assert (res["neu"], res["fehler"]) == (1, 1)


def test_login_settings_are_checked():
    errs = bank.pruefen(bank.Zugang(name="X Bank", blz="123", server="http://bank.example/", benutzer="",
                                    tan_verfahren="92"))
    assert set(errs) == {"name", "blz", "server", "benutzer", "tan_verfahren"}


def test_bank_run_counts_only_when_set_up(demo):
    with DB.session(demo) as con:
        assert "bank" not in [j["name"] for j in jobs.status(con)]
        bank.zugang_setzen(con, bank.Zugang(name="b1", blz="12345678", server="https://x.example/", benutzer="u"))
        assert "bank" in [j["name"] for j in jobs.status(con)]


def test_demo_bank_in_the_app(demo):
    with DB.session(demo) as con:
        load_into(con, demo)
        bank.zugang_setzen(con, bank.Zugang(name="beispielbank", bank="Beispielbank (erfunden)", blz="00000000",
                                            server="https://fints.beispielbank.example/", benutzer="demo"))
    auth.set_passphrase(demo, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    assert "Beispielbank" in c.get("/bank").text and "Freigabe" not in c.get("/").text
    r = c.post("/bank/beispielbank/abrufen", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/bank/tan/")
    t = c.get(r.headers["location"]).text
    assert "In der App freigegeben" in t and 'name="tan"' not in t and "Freigabe für Beispielbank (erfunden)" in t
    r = c.post(r.headers["location"], headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/bank?neu=")
    t = c.get(r.headers["location"]).text
    assert "Abruf fertig" in t and "8.412,37" in t and "nicht als FinTS-Konto" in t and "Keine PIN" not in t
    assert c.post("/bank/tan/unbekannt", headers=ORIGIN).status_code == 404
    assert c.post("/bank/nichtda/abrufen", headers=ORIGIN).status_code == 422
    # a second download needs no approval: the demo bank knows this "device" now
    r = c.post("/bank/beispielbank/abrufen", headers=ORIGIN, follow_redirects=False)
    assert r.headers["location"].startswith("/bank?neu=0")


# ── the FinTS adapter, against a stand-in for the library ──────────────────────────────────────────────────────────

class _NeedTAN:
    def __init__(self, challenge, decoupled=False):
        self.challenge, self.decoupled = challenge, decoupled


class _Amount:
    def __init__(self, amount, currency="EUR"):
        self.amount, self.currency = Decimal(amount), currency


class _Tx:
    def __init__(self, **data):
        self.data = data


class _Acc:
    def __init__(self, iban):
        self.iban = iban


class _Client:
    """Stands in for FinTS3PinTanClient: an approval at login, one for the transactions, then data."""
    log: list = []
    angebot = {"999": "Einschritt", "920": "BestSign", "930": "mobileTAN"}

    def __init__(self, blz, user, pin, server, customer_id=None, tan_medium=None, product_id=None, from_data=None):
        _Client.log = [("init", blz, user, server, customer_id, product_id, from_data)]
        self.init_tan_response = _NeedTAN("Login freigeben", decoupled=True)
        self.selected_tan_medium, self._mech, self._fetched = tan_medium, None, False

    def __enter__(self):
        _Client.log.append(("enter",))
        return self

    def __exit__(self, *exc):
        _Client.log.append(("exit",))

    def fetch_tan_mechanisms(self):
        _Client.log.append(("fetch",))
        self._fetched = True

    def get_tan_mechanisms(self):
        return {k: types.SimpleNamespace(name=v) for k, v in self.angebot.items()} if self._fetched else {}

    def get_current_tan_mechanism(self):
        return self._mech

    def set_tan_mechanism(self, n):
        _Client.log.append(("mechanism", n))
        self._mech = n

    def is_tan_media_required(self):
        return False

    def get_sepa_accounts(self):
        return [_Acc("XX66000000000000000066"), _Acc(PRIVAT)]

    def get_balance(self, acc):
        return types.SimpleNamespace(amount=_Amount("1234.56"), date=date(2026, 12, 1))

    def get_transactions(self, acc, start_date, end_date):
        _Client.log.append(("transactions", acc.iban, start_date, end_date))
        return _NeedTAN("Umsätze freigeben", decoupled=False)

    def send_tan(self, res, tan):
        _Client.log.append(("tan", res.challenge, tan))
        if res.challenge == "Umsätze freigeben":
            return [_Tx(date=date(2026, 11, 2), entry_date=date(2026, 11, 3), amount=_Amount("-119.00"),
                        applicant_name="Dachdecker (erfunden)", applicant_iban="XX55 0000", purpose="Rechnung 7"),
                    _Tx(date=date(2026, 11, 4), amount=_Amount("900.00"), applicant_name=None, purpose=["Miete", "11"])]
        return None

    def deconstruct(self, including_private=False):
        return b"state"

    def simple_sepa_transfer(self, *a, **kw):       # present in the real library; must stay unreachable
        raise AssertionError("payment reached")


@pytest.fixture
def fake_fints(monkeypatch):
    client_mod = types.ModuleType("fints.client")
    client_mod.FinTS3PinTanClient, client_mod.NeedTANResponse = _Client, _NeedTAN
    monkeypatch.setitem(sys.modules, "fints", types.ModuleType("fints"))
    monkeypatch.setitem(sys.modules, "fints.client", client_mod)


def test_fints_adapter_reads_only_known_accounts_and_answers_its_own_tan_requests(fake_fints):
    z = bank.Zugang(name="pb", blz="12345678", server="https://fints.bank.example/", benutzer="u1",
                    tan_verfahren="920")
    gen = BF.ablauf(z, PIN, "PRODUKT", None, date(2026, 11, 1), date(2026, 12, 2), {"XX66000000000000000066"})
    a = next(gen)
    assert a.decoupled and a.text == "Login freigeben"
    a = gen.send(None)
    assert not a.decoupled and a.text == "Umsätze freigeben"
    with pytest.raises(StopIteration) as stop:
        gen.send("123456")
    ab = stop.value.value
    assert ab.client_daten == b"state"
    assert [k.iban for k in ab.konten] == ["XX66000000000000000066", PRIVAT] and ab.konten[1].umsaetze == []
    k = ab.konten[0]
    assert k.saldo == Decimal("1234.56") and k.saldo_datum == "2026-12-01"
    assert k.umsaetze[0] == {"buchungstag": date(2026, 11, 3), "betrag": Decimal("-119.00"), "waehrung": "EUR",
                             "gegenseite": "Dachdecker (erfunden)", "gegen_iban": "XX55 0000", "zweck": "Rechnung 7"}
    assert k.umsaetze[1]["buchungstag"] == date(2026, 11, 4) and k.umsaetze[1]["zweck"] == "Miete 11"
    assert ("mechanism", "920") in _Client.log and _Client.log[-1] == ("exit",)
    assert [e for e in _Client.log if e[0] == "transactions"] == [("transactions", "XX66000000000000000066",
                                                                  date(2026, 11, 1), date(2026, 12, 2))]
    assert ("tan", "Umsätze freigeben", "123456") in _Client.log


def test_no_tan_method_is_guessed(fake_fints):
    z = bank.Zugang(name="pb", blz="12345678", server="https://fints.bank.example/", benutzer="u1")
    with pytest.raises(bank.BankFehler, match="Bitte ein TAN-Verfahren wählen.*920: BestSign.*930: mobileTAN"):
        next(BF.ablauf(z, PIN, "PRODUKT", None, HEUTE, HEUTE, set()))
    z.tan_verfahren = "940"
    with pytest.raises(bank.BankFehler, match="940 bietet die Bank nicht an"):
        next(BF.ablauf(z, PIN, "PRODUKT", None, HEUTE, HEUTE, set()))
    assert not [e for e in _Client.log if e[0] in ("enter", "mechanism")]


def test_the_door_refuses_a_tan_for_a_request_it_did_not_make(fake_fints):
    door = BF.NurLesenBank(_Client("1", "u", PIN, "https://x.example/"), _NeedTAN)
    with pytest.raises(bank.BankFehler, match="eigene Leseanfrage"):
        door.send_tan(_NeedTAN("fremd"), "123456")
    assert not hasattr(door, "simple_sepa_transfer") and not hasattr(door, "sepa_transfer")


def test_without_the_library_the_download_says_so(monkeypatch):
    monkeypatch.setitem(sys.modules, "fints.client", None)
    z = bank.Zugang(name="pb", blz="12345678", server="https://x.example/", benutzer="u")
    with pytest.raises(bank.BankFehler, match="nicht installiert"):
        next(BF.ablauf(z, PIN, "P", None, HEUTE, HEUTE, set()))


def test_the_library_has_the_names_the_adapter_uses():
    """Runs once python-fints is installed (F2): the adapter's assumptions, checked against the real thing."""
    import inspect
    client = pytest.importorskip("fints.client")
    pintan = inspect.signature(client.FinTS3PinTanClient.__init__).parameters
    base = inspect.signature(client.FinTS3Client.__init__).parameters          # reached through **kwargs
    assert list(pintan)[1:7] == ["bank_identifier", "user_id", "pin", "server", "customer_id", "tan_medium"]
    assert "product_id" in base and "from_data" in base
    for m in ("get_sepa_accounts", "get_balance", "get_transactions", "send_tan", "deconstruct", "__enter__",
              "__exit__", "fetch_tan_mechanisms", "get_tan_mechanisms", "get_current_tan_mechanism",
              "set_tan_mechanism", "is_tan_media_required", "get_tan_media", "set_tan_medium"):
        assert hasattr(client.FinTS3PinTanClient, m), m
    assert "including_private" in inspect.signature(client.FinTS3PinTanClient.deconstruct).parameters
    tx = inspect.signature(client.FinTS3PinTanClient.get_transactions).parameters
    assert "start_date" in tx and "end_date" in tx and tx["include_pending"].default is False
    for attr in ("challenge", "decoupled", "challenge_matrix"):
        assert hasattr(client.NeedTANResponse, attr), attr


MT940 = (":20:STARTUMS\r\n:25:12345678/0000000001\r\n:28C:0\r\n:60F:C261130EUR1000,00\r\n"
         ":61:2612011202D119,00NMSCNONREF\r\n"
         ":86:177?00SEPA-UEBERWEISUNG?20SVWZ+Rechnung 7?30XXXXXXXX?31XX550000000000000055?32Dachdecker erfunden\r\n"
         ":61:2612021202C900,00NMSCNONREF\r\n:86:166?00GUTSCHRIFT?20Miete Dezember?32Mieter erfunden\r\n"
         ":62F:C261202EUR1781,00\r\n-")


def test_real_mt940_lines_map_to_booking_day_and_signed_amount():
    """The library's own parser on an invented statement: booking day (not value date), sign, currency."""
    utils = pytest.importorskip("fints.utils")
    txs = utils.mt940_to_array(MT940)
    a, b = (BF.umsatz_aus(t.data) for t in txs)
    assert a["buchungstag"] == date(2026, 12, 2) and a["betrag"] == Decimal("-119.00") and a["waehrung"] == "EUR"
    assert "Dachdecker erfunden" in a["gegenseite"] and "Rechnung 7" in a["zweck"]
    assert b["buchungstag"] == date(2026, 12, 2) and b["betrag"] == Decimal("900.00")
    z = bank.zeile_aus(a, 1)
    assert (z.buchungstag, z.betrag_cent) == ("2026-12-02", -11900)


def test_real_balance_maps_sign_and_day():
    models = pytest.importorskip("mt940.models")
    saldo, tag = BF.saldo_aus(models.Balance("D", "12.5", date(2026, 12, 1), currency="EUR"))
    assert saldo == Decimal("-12.5") and tag == "2026-12-01"


def test_the_full_iban_stays_out_of_the_log(setup):
    bank.starten(setup, "testbank", fabrik=FakeBank([u(date(2026, 11, 3), "900.00")]), heute=HEUTE)
    with DB.session(setup) as con:
        log = " ".join(str(tuple(r)) for r in con.execute("SELECT * FROM protokoll"))
    assert "XX66 … 0066" in log and bank.iban_norm(IBAN) not in log and IBAN not in log
    assert S.short_iban(IBAN) == "XX66 … 0066"
