"""The only file that touches the FinTS library (python-fints, LGPL-3.0, imported lazily).

Read only: the client is wrapped in `NurLesenBank`, which offers the reading calls (accounts, balance, transactions),
the TAN method choice, and `send_tan` for a TAN request that one of those reading calls returned, nothing else. The
library's payment calls are not reachable through it, and tests/test_guards.py checks that their names do not appear
in the cockpit's source.

Only accounts whose IBAN the cockpit knows (account set to "FinTS") are downloaded; other accounts of the same login
(private ones, for example) are listed by IBAN only.

Checked against the installed python-fints 5.0.1 and mt-940 5.1.3 (02.12.2026; tests/test_bank.py repeats the checks
whenever the package is present):
- `FinTS3PinTanClient(blz, user, pin, server, customer_id, tan_medium, product_id=..., from_data=...)`; product_id
  is mandatory; `tan_medium` is the medium's name. `deconstruct(including_private=True)` keeps system id, bank and
  user parameters and the chosen TAN method, never the PIN; the blob is stored in the encrypted database.
- Before the first dialog the library must learn the bank's TAN methods (`fetch_tan_mechanisms`, as its own
  bootstrap helper does). If the bank offers more than one and none is configured, the download stops and lists them:
  the library would otherwise take the first one.
- Transactions come as mt940 (or, as fallback, camt converted to the same keys): `entry_date` is the booking day,
  `date` the value date, `amount` an Amount with signed `.amount` and `.currency`. With mt-940 5.x the counterparty
  account (?31) is put in front of `applicant_name`; a separate IBAN only exists as `applicant_iban` (camt) or
  `gvc_applicant_iban` (SEPA keywords in the purpose).
- `get_balance` returns an mt940 Balance: `.amount.amount` (signed), `.amount.currency`, `.date`.
- The library logs whole dialog messages at DEBUG; its logger is held at WARNING here.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Optional

from .bank import Abholung, BankFehler, KontoDaten, TanAnfrage, Zugang, iban_norm


class NurLesenBank:
    """The door to the FinTS client. Reading calls only; a TAN goes only to a request this door handed out."""

    def __init__(self, client, tan_typ):
        self._c = client
        self._tan_typ = tan_typ
        self._eigene: list = []

    def __enter__(self):
        self._c.__enter__()
        return self

    def __exit__(self, *exc):
        return self._c.__exit__(*exc)

    def _merken(self, res):
        if isinstance(res, self._tan_typ):
            self._eigene.append(res)
        return res

    def ist_tan_anfrage(self, res) -> bool:
        return isinstance(res, self._tan_typ)

    @property
    def init_tan_response(self):
        return self._merken(getattr(self._c, "init_tan_response", None))

    def tan_einrichten(self, verfahren: str) -> None:
        """Choose the TAN method and, if the bank needs one, the medium. Chooses only what is configured or what is
        the bank's single offer; otherwise stops with the list."""
        c = self._c
        if not c.get_current_tan_mechanism() or not c.get_tan_mechanisms():
            c.fetch_tan_mechanisms()
        angebot = {k: v for k, v in c.get_tan_mechanisms().items() if k != "999"}
        liste = ", ".join(f"{k}: {getattr(v, 'name', '?')}" for k, v in angebot.items()) or "keins"
        if verfahren:
            if verfahren not in angebot:
                raise BankFehler(f"TAN-Verfahren {verfahren} bietet die Bank nicht an (angeboten: {liste})")
            c.set_tan_mechanism(verfahren)
        elif len(angebot) == 1:
            c.set_tan_mechanism(next(iter(angebot)))
        else:
            raise BankFehler(f"Bitte ein TAN-Verfahren wählen (bank-einrichten --tan-verfahren …); angeboten: {liste}")
        if c.selected_tan_medium is None and c.is_tan_media_required():
            _, medien = c.get_tan_media()
            if len(medien) == 1:
                c.set_tan_medium(medien[0])
            elif not medien:
                c.selected_tan_medium = ""          # the library's own handling when the bank lists none
            else:
                namen = ", ".join(str(getattr(m, "tan_medium_name", "?")) for m in medien)
                raise BankFehler(f"Bitte ein TAN-Medium wählen (bank-einrichten --tan-medium …); vorhanden: {namen}")

    def get_sepa_accounts(self):
        return self._merken(self._c.get_sepa_accounts())

    def get_balance(self, konto):
        return self._merken(self._c.get_balance(konto))

    def get_transactions(self, konto, von: date, bis: date):
        return self._merken(self._c.get_transactions(konto, start_date=von, end_date=bis))

    def send_tan(self, anfrage, tan: str):
        if not any(a is anfrage for a in self._eigene):
            raise BankFehler("TAN nur für eine eigene Leseanfrage")
        self._eigene = [a for a in self._eigene if a is not anfrage]
        return self._merken(self._c.send_tan(anfrage, tan))

    def deconstruct(self) -> bytes:
        return self._c.deconstruct(including_private=True)


def _text(res) -> str:
    t = getattr(res, "challenge", None) or ""
    return str(t)[:500] or "Die Bank bittet um eine Freigabe."


def _bis_fertig(door: NurLesenBank, res):
    """Answer TAN requests until the bank sends the result."""
    while door.ist_tan_anfrage(res):
        anfrage = TanAnfrage(text=_text(res), decoupled=bool(getattr(res, "decoupled", False)),
                             mit_bild=bool(getattr(res, "challenge_matrix", None)))
        tan = yield anfrage
        res = door.send_tan(res, tan or "")
    return res


def _tag(d) -> Optional[date]:
    if isinstance(d, date):
        return date(d.year, d.month, d.day)
    return None


def umsatz_aus(data: dict) -> dict:
    """An mt940 transaction's fields in the cockpit's neutral shape. Missing fields stay missing (bank.zeile_aus then
    refuses the line); nothing is filled in."""
    amount = data.get("amount")
    zweck = data.get("purpose")
    if isinstance(zweck, (list, tuple)):
        zweck = " ".join(str(x) for x in zweck if x)
    return {
        "buchungstag": _tag(data.get("entry_date")) or _tag(data.get("date")),
        "betrag": getattr(amount, "amount", None),
        "waehrung": getattr(amount, "currency", None),
        "gegenseite": data.get("applicant_name") or "",
        "gegen_iban": data.get("applicant_iban") or data.get("gvc_applicant_iban") or "",
        "zweck": zweck or "",
    }


def saldo_aus(balance) -> tuple[Optional[Decimal], Optional[str]]:
    amount = getattr(balance, "amount", None)
    betrag = getattr(amount, "amount", None)
    if getattr(amount, "currency", "EUR") != "EUR" or betrag is None:
        return None, None
    tag = _tag(getattr(balance, "date", None))
    return Decimal(betrag), tag.isoformat() if tag else None


def ablauf(z: Zugang, pin: str, produkt: str, client_daten: Optional[bytes], von: date, bis: date, ibans: set[str]):
    """One download (a generator, see bank.Ablauf)."""
    try:
        from fints.client import FinTS3PinTanClient, NeedTANResponse
    except ImportError:
        raise BankFehler("python-fints ist nicht installiert") from None
    if not produkt:
        raise BankFehler("keine FinTS-Produkt-ID im Tresor (python -m cockpit set-secret fints_produkt_id)")
    logging.getLogger("fints").setLevel(logging.WARNING)       # its debug log would contain the dialog messages
    client = FinTS3PinTanClient(z.blz, z.benutzer, pin, z.server, customer_id=z.kunde or None,
                                tan_medium=z.tan_medium or None, product_id=produkt, from_data=client_daten)
    door = NurLesenBank(client, NeedTANResponse)
    door.tan_einrichten(z.tan_verfahren)
    konten: list[KontoDaten] = []
    with door:
        if door.init_tan_response is not None:
            yield from _bis_fertig(door, door.init_tan_response)
        accounts = yield from _bis_fertig(door, door.get_sepa_accounts())
        for acc in accounts or []:
            iban = iban_norm(getattr(acc, "iban", ""))
            if iban not in ibans:
                konten.append(KontoDaten(iban))                    # listed only, nothing downloaded
                continue
            bal = yield from _bis_fertig(door, door.get_balance(acc))
            saldo, saldo_tag = saldo_aus(bal)
            txs = yield from _bis_fertig(door, door.get_transactions(acc, von, bis))
            konten.append(KontoDaten(iban, saldo, saldo_tag, [umsatz_aus(getattr(t, "data", {}) or {})
                                                                for t in txs or []]))
    return Abholung(konten, door.deconstruct())
