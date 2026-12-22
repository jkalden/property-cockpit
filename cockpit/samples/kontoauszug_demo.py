"""An invented CSV account statement of an invented bank ("Beispielbank"), relative to a given day, for the demo and
the tests. It mimics what bank exports look like (a preamble, a header row, German number format, Windows-1252, a
closing balance line) without copying any real bank's format. IBANs use the country code XX, which does not exist."""
from __future__ import annotations

from datetime import date


def _monat(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


def build(heute: date) -> bytes:
    rows = []
    for back in (3, 2, 1):
        m = _monat(heute, -back)
        rows.append((m.replace(day=2), "Speichenwerk Fahrräder (erfunden)", "XX11 0000 0000 0000 0001",
                     f"Miete {m.strftime('%m/%Y')} Halle vorn", "2.082,50"))
        # the storage tenant pays one month only in part
        lager = "2.856,00" if back != 2 else "2.000,00"
        rows.append((m.replace(day=3), "Kistenlager Nord (erfunden)", "XX22 0000 0000 0000 0002",
                     f"Lagermiete {m.strftime('%m/%Y')}", lager))
        rows.append((m.replace(day=1), "Ostrowski, Familie (erfunden)", "XX33 0000 0000 0000 0003",
                     "Miete Wohnung", "900,00"))
    rows.append((_monat(heute, -1).replace(day=15), "Stadtwerke Lindhagen (erfunden)", "XX44 0000 0000 0000 0004",
                 "Erstattung Abschlag", "47,11"))
    rows.append((_monat(heute, -1).replace(day=20), "Dachdecker Beispiel (erfunden)", "XX55 0000 0000 0000 0005",
                 "Rechnung 2026-117", "-1.190,00"))
    lines = ["Umsätze Mietkonto Hafenkante (erfunden);;;;;", "Zeitraum;letzte drei Monate;;;;", ";;;;;",
             "Buchungstag;Wertstellung;Auftraggeber / Empfänger;IBAN;Verwendungszweck;Betrag (EUR)"]
    for d, wer, iban, zweck, betrag in sorted(rows):
        lines.append(f"{d.strftime('%d.%m.%Y')};{d.strftime('%d.%m.%Y')};{wer};{iban};{zweck};{betrag}")
    lines.append(";;;;Kontostand;12.345,67")
    return ("\r\n".join(lines) + "\r\n").encode("cp1252")


PROFIL = {"kopfzeile": 3, "spalten": {"datum": 0, "betrag": 5, "haben": None, "soll": None, "gegenseite": 2,
                                      "gegen_iban": 3, "zweck": 4}, "datumsformat": "dmy", "dezimal": ","}
