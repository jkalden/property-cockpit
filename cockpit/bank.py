"""Bank downloads over FinTS (milestone 8). READ ONLY: balances and transactions, nothing else.

How read-only is enforced:
1. The cockpit has no code that orders a payment. The FinTS library is touched in exactly one file (bank_fints.py),
   through a door that lets through reading calls only, and answers a TAN only for a request that door made itself.
2. tests/test_guards.py checks that `fints` is imported nowhere else and that no payment call (transfer, debit,
   payee verification) appears in the source.

A download is a short conversation with the bank. When the bank asks for a TAN (PSD2: at the first login on a new
device and again when the last one is older than 90 days), the conversation pauses: the owner approves in the
banking app (BestSign, pushTAN: "decoupled") and presses "Freigegeben", or types a TAN. The paused conversation lives
in this process's memory only, for at most ten minutes; it is never written to disk. A TAN is passed straight to the
bank and never stored or logged.

The scheduled run ("bank", triggered by n8n) never waits for a TAN: when the bank wants one it stops, and the start
page asks the owner to download once in the app.

Transactions go into `umsatz` through the same function as CSV files (csvimport.einfuegen), so a CSV file and a bank
download of the same days do not double anything. Lines the bank sends without a usable date, amount or currency are
counted as unreadable, never guessed.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Generator, Optional, Union

from . import audit, paths, secretstore
from . import csvimport as C
from . import db as DB

ERSTER_ABRUF_TAGE = 89          # first download: this many days back (more usually needs a TAN every time)
UEBERLAPPUNG_TAGE = 10          # later downloads start this many days before the last one ended (late bookings)
FREIGABE_TAGE = 90              # PSD2: a TAN again after 90 days
ERINNERUNG_AB_TAGEN = 80
VORGANG_SEKUNDEN = 600


class BankFehler(RuntimeError):
    pass


# ── configuration ──────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Zugang:
    """One bank login. The PIN is in the secret store as bank_pin-<name>; nothing here is secret."""
    name: str
    bank: str = ""                  # shown only
    blz: str = ""
    server: str = ""                # the bank's FinTS URL, https only
    benutzer: str = ""              # "Benutzerkennung" / login name
    kunde: str = ""                 # "Kundenkennung", if the bank uses a different one
    tan_verfahren: str = ""         # the bank's number for the TAN method, e.g. the one for BestSign
    tan_medium: str = ""            # the device name, if the bank asks for one


NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{1,30}")


def pruefen(z: Zugang) -> dict:
    errors = {}
    if not NAME_RE.fullmatch(z.name or ""):
        errors["name"] = "2 bis 31 Zeichen: Kleinbuchstaben, Ziffern, - oder _"
    if not re.fullmatch(r"\d{8}", z.blz or ""):
        errors["blz"] = "8 Ziffern"
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/\S*)?", z.server or ""):
        errors["server"] = "eine https-Adresse"
    if not (z.benutzer or "").strip():
        errors["benutzer"] = "fehlt"
    if z.tan_verfahren and not re.fullmatch(r"\d{3}", z.tan_verfahren):
        errors["tan_verfahren"] = "drei Ziffern (die Nummer der Bank für das Verfahren)"
    return errors


def zugaenge(con) -> list[Zugang]:
    return [Zugang(**json.loads(r[0])) for r in
            con.execute("SELECT value_json FROM settings WHERE key LIKE 'bank:%' ORDER BY key")]


def zugang(con, name: str) -> Optional[Zugang]:
    r = con.execute("SELECT value_json FROM settings WHERE key=?", ("bank:" + name,)).fetchone()
    return Zugang(**json.loads(r[0])) if r else None


def zugang_setzen(con, z: Zugang) -> None:
    errors = pruefen(z)
    if errors:
        raise BankFehler("; ".join(f"{k}: {v}" for k, v in errors.items()))
    with DB.tx(con):
        con.execute("INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES (?,?,?)",
                    ("bank:" + z.name, json.dumps(asdict(z)), DB.now_utc()))
        con.execute("INSERT OR IGNORE INTO bank_zugang(name) VALUES (?)", (z.name,))
        audit.log(con, "bank_zugang", actor=audit.OWNER, note=f"{z.name}: BLZ {z.blz}, {z.server}")


def iban_norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", "", s or "").upper()


# ── what a download returns ────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class TanAnfrage:
    """The bank wants a TAN. `decoupled`: approve in the banking app, then confirm (no TAN to type)."""
    text: str
    decoupled: bool
    mit_bild: bool = False          # photoTAN / QR: not supported, the owner picks an app method instead


@dataclass
class KontoDaten:
    iban: str
    saldo: Optional[Decimal] = None
    saldo_datum: Optional[str] = None
    umsaetze: list[dict] = field(default_factory=list)   # neutral: buchungstag, betrag, waehrung, gegenseite, ...


@dataclass
class Abholung:
    konten: list[KontoDaten]
    client_daten: Optional[bytes] = None    # the library's cached bank parameters, for the next login
    tan_gegeben: bool = False


# A download: a generator that yields TanAnfrage, receives the TAN (or None for "approved in the app"),
# and returns an Abholung. Made by bank_fints.ablauf (real bank) or samples.bank_demo (demo folders, tests).
Ablauf = Generator[TanAnfrage, Optional[str], Abholung]
AblaufFabrik = Callable[..., Ablauf]


def zeile_aus(u: dict, nr: int) -> Union[C.Zeile, str]:
    """A bank line in the neutral shape, checked. Returns the line or why it was not taken."""
    tag = u.get("buchungstag")
    if not isinstance(tag, date):
        return "ohne Buchungstag"
    if (u.get("waehrung") or "EUR") != "EUR":
        return f"Währung {u.get('waehrung')}"
    try:
        betrag = Decimal(u.get("betrag"))
    except (InvalidOperation, TypeError, ValueError):
        return "ohne lesbaren Betrag"
    cent = betrag * 100
    if cent != cent.to_integral_value():
        return "Betrag mit mehr als zwei Nachkommastellen"
    return C.Zeile(nr, tag.isoformat(), int(cent), (u.get("gegenseite") or "")[:200],
                   iban_norm(u.get("gegen_iban"))[:40], (u.get("zweck") or "")[:500])


# ── paused downloads (memory only) ─────────────────────────────────────────────────────────────────────────────────

@dataclass
class _Vorgang:
    zugang: str
    gen: Ablauf
    anfrage: TanAnfrage
    von: date
    bis: date
    start: float
    lock: threading.Lock = field(default_factory=threading.Lock)


_VORGAENGE: dict[str, _Vorgang] = {}
_REG_LOCK = threading.Lock()


def _aufraeumen(jetzt: Optional[float] = None) -> None:
    jetzt = time.monotonic() if jetzt is None else jetzt
    with _REG_LOCK:
        alt = [k for k, v in _VORGAENGE.items() if jetzt - v.start > VORGANG_SEKUNDEN]
        weg = [_VORGAENGE.pop(k) for k in alt]
    for v in weg:
        v.gen.close()                       # ends the bank dialog


def offen(vid: str) -> Optional[_Vorgang]:
    _aufraeumen()
    return _VORGAENGE.get(vid)


def abbrechen(vid: str) -> None:
    with _REG_LOCK:
        v = _VORGAENGE.pop(vid, None)
    if v is not None:
        v.gen.close()


@dataclass
class Schritt:
    fertig: bool
    vorgang: str = ""
    anfrage: Optional[TanAnfrage] = None
    ergebnis: Optional[dict] = None


def _fabrik(lay: paths.Layout, fabrik: Optional[AblaufFabrik]) -> AblaufFabrik:
    if fabrik is not None:
        return fabrik
    if lay.kind == "demo":                  # a demo folder never talks to a bank
        from .samples.bank_demo import ablauf
        return ablauf
    from .bank_fints import ablauf
    return ablauf


def zeitraum(con, name: str, heute: date) -> tuple[date, date]:
    r = con.execute("SELECT max(bis) FROM bank_abruf WHERE zugang=?", (name,)).fetchone()
    if r[0]:
        von = date.fromisoformat(r[0]) - timedelta(days=UEBERLAPPUNG_TAGE)
    else:
        von = heute - timedelta(days=ERSTER_ABRUF_TAGE)
    return max(von, heute - timedelta(days=ERSTER_ABRUF_TAGE)), heute


def starten(lay: paths.Layout, name: str, fabrik: Optional[AblaufFabrik] = None, heute: Optional[date] = None,
            mit_tan: bool = True) -> Schritt:
    """Start a download. `mit_tan=False` (the scheduled run): when the bank wants a TAN, stop and note it."""
    heute = heute or date.today()
    with DB.session(lay) as con:
        z = zugang(con, name)
        if z is None:
            raise BankFehler(f"Bankzugang {name} ist nicht eingerichtet")
        pin = "demo-pin" if lay.kind == "demo" and fabrik is None else secretstore.get(secretstore.BANK_PIN, name)
        if not pin:
            raise BankFehler(f"keine PIN für {name} im Tresor (python -m cockpit bank-einrichten {name})")
        produkt = secretstore.get(secretstore.FINTS_PRODUKT) or ""
        st = con.execute("SELECT client_daten FROM bank_zugang WHERE name=?", (name,)).fetchone()
        von, bis = zeitraum(con, name, heute)
        ibans = {iban_norm(r[0]) for r in con.execute(
            "SELECT iban FROM konto WHERE zugriff='fints' AND iban IS NOT NULL AND archiviert_am IS NULL")}
    gen = _fabrik(lay, fabrik)(z, pin, produkt, st[0] if st else None, von, bis, ibans)
    del pin
    return _treiben(lay, name, gen, None, von, bis, mit_tan, erster=True)


def weiter(lay: paths.Layout, vid: str, tan: Optional[str]) -> Schritt:
    """Continue a paused download with the TAN (or None: approved in the app)."""
    v = offen(vid)
    if v is None:
        raise BankFehler("Der Abruf ist abgelaufen oder unbekannt. Bitte neu starten.")
    if tan is not None:
        tan = tan.strip()
        if not re.fullmatch(r"[A-Za-z0-9]{4,12}", tan):
            raise BankFehler("Die TAN sieht nicht aus wie eine TAN (4 bis 12 Buchstaben oder Ziffern).")
    if not v.lock.acquire(blocking=False):
        raise BankFehler("Dieser Abruf läuft gerade schon.")
    try:
        with _REG_LOCK:
            _VORGAENGE.pop(vid, None)
        return _treiben(lay, v.zugang, v.gen, tan, v.von, v.bis, True, erster=False)
    finally:
        v.lock.release()


def _treiben(lay, name: str, gen: Ablauf, tan: Optional[str], von: date, bis: date, mit_tan: bool,
             erster: bool) -> Schritt:
    try:
        anfrage = next(gen) if erster else gen.send(tan)
    except StopIteration as stop:
        abholung: Abholung = stop.value
        if not erster:
            abholung.tan_gegeben = True
        return Schritt(True, ergebnis=einspielen(lay, name, abholung, von, bis))
    except BankFehler as e:
        _notieren(lay, name, fehler=str(e))
        raise
    except Exception as e:                  # the library, the network, the bank: noted, the app goes on
        msg = f"{type(e).__name__}: {e}"
        pin = secretstore.get(secretstore.BANK_PIN, name)
        if pin:
            msg = msg.replace(pin, "***")   # should a message ever carry it, it is not kept
        msg = msg[:300]
        _notieren(lay, name, fehler=msg)
        raise BankFehler(f"Abruf fehlgeschlagen ({msg})") from None
    if not mit_tan:
        gen.close()
        _notieren(lay, name, tan_noetig=True)
        return Schritt(False, anfrage=anfrage)
    vid = secrets.token_urlsafe(18)
    with _REG_LOCK:
        _VORGAENGE[vid] = _Vorgang(name, gen, anfrage, von, bis, time.monotonic())
    _notieren(lay, name, tan_noetig=True)
    return Schritt(False, vorgang=vid, anfrage=anfrage)


def _notieren(lay, name: str, fehler: Optional[str] = None, tan_noetig: bool = False) -> None:
    now = DB.now_utc()
    with DB.session(lay) as con, DB.tx(con):
        con.execute("INSERT OR IGNORE INTO bank_zugang(name) VALUES (?)", (name,))
        if fehler is not None:
            con.execute("UPDATE bank_zugang SET letzter_lauf=?, letzter_fehler=? WHERE name=?", (now, fehler, name))
        if tan_noetig:
            con.execute("UPDATE bank_zugang SET letzter_lauf=?, tan_noetig_seit=coalesce(tan_noetig_seit, ?) "
                        "WHERE name=?", (now, now, name))


def einspielen(lay: paths.Layout, name: str, ab: Abholung, von: date, bis: date) -> dict:
    """Store a finished download: transactions of accounts the cockpit knows (by IBAN, account set to FinTS),
    balances, and the login's state. Accounts the bank sends that the cockpit does not know are only listed."""
    out = {"konten": [], "unbekannt": [], "neu": 0, "doppelt": 0, "fehler": 0}
    with DB.session(lay) as con:
        konten = {iban_norm(r["iban"]): r for r in
                  con.execute("SELECT id, bezeichnung, iban FROM konto WHERE zugriff='fints' AND iban IS NOT NULL "
                              "AND archiviert_am IS NULL")}
        with DB.tx(con):
            for kd in ab.konten:
                iban = iban_norm(kd.iban)
                k = konten.get(iban)
                if k is None:
                    out["unbekannt"].append(iban)
                    continue
                zeilen, fehler = [], 0
                for nr, u in enumerate(kd.umsaetze, start=1):
                    z = zeile_aus(u, nr)
                    if isinstance(z, str):
                        fehler += 1
                    else:
                        zeilen.append(z)
                sha = hashlib.sha256(json.dumps([asdict(z) for z in zeilen]).encode()).hexdigest()
                res = C.einfuegen(con, k["id"], zeilen, f"Bank {name} {von.isoformat()}–{bis.isoformat()}", sha,
                                  fehler, actor=audit.SYSTEM)
                saldo = None
                if kd.saldo is not None:
                    s = Decimal(kd.saldo) * 100
                    saldo = int(s) if s == s.to_integral_value() else None
                con.execute("INSERT INTO bank_abruf(zugang, konto_id, iban, von, bis, saldo_cent, saldo_datum, "
                            "zeilen, neu, doppelt, fehler, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (name, k["id"], iban, von.isoformat(), bis.isoformat(), saldo, kd.saldo_datum,
                             len(kd.umsaetze), res["neu"], res["doppelt"], fehler, DB.now_utc()))
                out["konten"].append({"konto": k["bezeichnung"], **res})
                for key in ("neu", "doppelt", "fehler"):
                    out[key] += res[key]
            now = DB.now_utc()
            con.execute("INSERT OR IGNORE INTO bank_zugang(name) VALUES (?)", (name,))
            con.execute("UPDATE bank_zugang SET letzter_lauf=?, letzter_ok=?, letzter_fehler=NULL, "
                        "tan_noetig_seit=NULL, client_daten=coalesce(?, client_daten) WHERE name=?",
                        (now, now, ab.client_daten, name))
            if ab.tan_gegeben:
                con.execute("UPDATE bank_zugang SET letzte_freigabe=? WHERE name=?", (now, name))
            audit.log(con, "bank_abruf", actor=audit.SYSTEM, note=(
                f"{name}: {out['neu']} neu, {out['doppelt']} schon vorhanden, {out['fehler']} nicht lesbar"
                + (", mit Freigabe" if ab.tan_gegeben else "")
                + (f", {len(out['unbekannt'])} Konto/Konten ohne Gegenstück" if out["unbekannt"] else "")))
    return out


# ── status, hints, the scheduled run ───────────────────────────────────────────────────────────────────────────────

def status(con, heute: Optional[date] = None) -> list[dict]:
    heute = heute or date.today()
    out = []
    for z in zugaenge(con):
        st = con.execute("SELECT * FROM bank_zugang WHERE name=?", (z.name,)).fetchone()
        st = dict(st) if st else {}
        st.pop("client_daten", None)
        freigabe = st.get("letzte_freigabe")
        rest = None
        if freigabe:
            tag = datetime.fromisoformat(freigabe).astimezone(timezone.utc).date()
            rest = FREIGABE_TAGE - (heute - tag).days
        konten = [dict(r) for r in con.execute(
            "SELECT k.id, k.bezeichnung, k.iban, a.saldo_cent, a.saldo_datum, a.created_at FROM bank_abruf a "
            "JOIN konto k ON k.id=a.konto_id WHERE a.id IN (SELECT max(id) FROM bank_abruf WHERE zugang=? "
            "GROUP BY konto_id) ORDER BY k.bezeichnung", (z.name,))]
        out.append({"zugang": z, **st, "freigabe_rest_tage": rest, "konten": konten,
                    "pin": secretstore.get(secretstore.BANK_PIN, z.name) is not None})
    return out


def hinweise(con, heute: Optional[date] = None) -> list[str]:
    out = []
    for s in status(con, heute):
        name = s["zugang"].bank or s["zugang"].name
        if s.get("tan_noetig_seit"):
            out.append(f"{name}: die Bank möchte eine Freigabe. Einmal unter „Bank“ abrufen und in der App freigeben.")
        elif s["freigabe_rest_tage"] is not None and s["freigabe_rest_tage"] <= FREIGABE_TAGE - ERINNERUNG_AB_TAGEN:
            out.append(f"{name}: die Freigabe läuft in {max(s['freigabe_rest_tage'], 0)} Tagen ab. "
                       "Bei Gelegenheit einmal unter „Bank“ abrufen.")
        if s.get("letzter_fehler"):
            out.append(f"{name}: letzter Abruf fehlgeschlagen ({s['letzter_fehler']})")
    ohne = con.execute("SELECT bezeichnung FROM konto WHERE zugriff='fints' AND archiviert_am IS NULL AND "
                       "(iban IS NULL OR iban='')").fetchall()
    for r in ohne:
        out.append(f"Konto {r[0]}: Abruf per FinTS, aber keine IBAN eingetragen.")
    return out


def job(lay: paths.Layout) -> str:
    """The scheduled run: every login, without waiting for a TAN."""
    with DB.session(lay) as con:
        namen = [z.name for z in zugaenge(con)]
    teile, fehler = [], False
    for name in namen:
        try:
            s = starten(lay, name, mit_tan=False)
        except BankFehler as e:
            teile.append(f"{name}: {e}")
            fehler = True                   # every abort counts as a failed run; only a waiting TAN does not
            continue
        if s.fertig:
            teile.append(f"{name}: {s.ergebnis['neu']} neu")
        else:
            teile.append(f"{name}: Freigabe nötig, im Cockpit abrufen")
    if fehler:
        raise BankFehler("; ".join(teile))
    return "; ".join(teile) or "kein Bankzugang"
