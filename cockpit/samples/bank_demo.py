"""An invented bank for demo folders and tests: same shape as bank_fints.ablauf, no network. The first login asks
for an approval in the (invented) banking app, like a real bank does on a new device; later logins do not.
IBANs use the country code XX, which does not exist."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from ..bank import Abholung, KontoDaten, TanAnfrage, Zugang, iban_norm

GESCHAEFT = iban_norm("XX66 0000 0000 0000 0066")
PRIVAT = iban_norm("XX77 0000 0000 0000 0077")      # the same login's private account: listed, never downloaded


def umsaetze(von: date, bis: date) -> list[dict]:
    out = []
    tag = date(von.year, von.month, 1)
    while tag <= bis:
        for d, betrag, wer, zweck in (
            (tag.replace(day=5), "-238.00", "Kanzlei Beispiel Steuerberatung (erfunden)", "Honorar laufende Buchhaltung"),
            (tag.replace(day=15), "-59.90", "Bürobedarf Muster (erfunden)", "Rechnung Toner"),
            (tag.replace(day=28), "1500.00", "Grundstücksgemeinschaft Hafenkante (erfunden)", "Verwaltungsentgelt"),
        ):
            if von <= d <= bis:
                out.append({"buchungstag": d, "betrag": Decimal(betrag), "waehrung": "EUR", "gegenseite": wer,
                            "gegen_iban": "", "zweck": zweck})
        tag = (tag + timedelta(days=32)).replace(day=1)
    return out


def ablauf(z: Zugang, pin: str, produkt: str, client_daten: Optional[bytes], von: date, bis: date, ibans: set[str]):
    if client_daten is None:
        yield TanAnfrage("Beispielbank (erfunden): Bitte bestätigen Sie die Anmeldung in der App.", decoupled=True)
    konten = [KontoDaten(GESCHAEFT, Decimal("8412.37"), bis.isoformat(), umsaetze(von, bis))
              if GESCHAEFT in ibans else KontoDaten(GESCHAEFT), KontoDaten(PRIVAT)]
    return Abholung(konten, b"demo-bank-v1")
