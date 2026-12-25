"""Public holidays for the deadline shift of § 108 Abs. 3 AO (a deadline ending on a Saturday, Sunday or public
holiday ends on the next working day).

Which state's holidays count depends on the seat of the tax office, so every tax account carries its state
(`steuerkonto.land`). Covered: Hamburg (HH), Niedersachsen (NI), Schleswig-Holstein (SH); a tax office in
another state needs its holidays added here first. All three have the same holidays since 2018 (Reformationstag added); the
nationwide ones come from the federal holiday law and the Unification Treaty (3 October).

With an unknown state, only the nationwide holidays are used, and the deadline says so.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

LAENDER = (("HH", "Hamburg"), ("NI", "Niedersachsen"), ("SH", "Schleswig-Holstein"), ("unklar", "unklar"))


def ostersonntag(jahr: int) -> date:
    """Gregorian Easter Sunday (Anonymous Gregorian algorithm, Meeus/Jones/Butcher)."""
    a = jahr % 19
    b, c = divmod(jahr, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    monat = (h + l - 7 * m + 114) // 31
    tag = (h + l - 7 * m + 114) % 31 + 1
    return date(jahr, monat, tag)


@lru_cache(maxsize=64)
def feiertage(jahr: int, land: str = "unklar") -> dict[date, str]:
    o = ostersonntag(jahr)
    out = {
        date(jahr, 1, 1): "Neujahr",
        o - timedelta(days=2): "Karfreitag",
        o + timedelta(days=1): "Ostermontag",
        date(jahr, 5, 1): "Tag der Arbeit",
        o + timedelta(days=39): "Christi Himmelfahrt",
        o + timedelta(days=50): "Pfingstmontag",
        date(jahr, 10, 3): "Tag der Deutschen Einheit",
        date(jahr, 12, 25): "1. Weihnachtstag",
        date(jahr, 12, 26): "2. Weihnachtstag",
    }
    if land in ("HH", "NI", "SH") and jahr >= 2018:
        out[date(jahr, 10, 31)] = "Reformationstag"
    if land == "NW":                                      # only for the Minijob-Zentrale's bank days, see below
        out[o + timedelta(days=60)] = "Fronleichnam"
        out[date(jahr, 11, 1)] = "Allerheiligen"
    return out


def ist_werktag(d: date, land: str = "unklar") -> bool:
    return d.weekday() < 5 and d not in feiertage(d.year, land)


def naechster_werktag(d: date, land: str = "unklar") -> date:
    """§ 108 Abs. 3 AO: the deadline moves to the next working day."""
    while not ist_werktag(d, land):
        d += timedelta(days=1)
    return d


def voriger_werktag(d: date, land: str = "unklar") -> date:
    while not ist_werktag(d, land):
        d -= timedelta(days=1)
    return d


def ist_sv_bankarbeitstag(d: date) -> bool:
    """A bank working day for social insurance contributions paid to the Minijob-Zentrale: no weekend, no holiday
    at its seat (Nordrhein-Westfalen), and never 24.12. or 31.12. (minijob-zentrale.de, Fälligkeitstermine, read
    2026-12-15; notes/minijob.md)."""
    return ist_werktag(d, "NW") and (d.month, d.day) not in ((12, 24), (12, 31))


def letzter_sv_bankarbeitstag(jahr: int, monat: int, n: int) -> date:
    """The n-th last such bank working day of a month (n=1 is the last one)."""
    d = date(jahr + monat // 12, monat % 12 + 1, 1) - timedelta(days=1)
    while True:
        if ist_sv_bankarbeitstag(d):
            n -= 1
            if n == 0:
                return d
        d -= timedelta(days=1)
