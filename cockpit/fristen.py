"""Deadlines, computed in code from the master data and a rule catalogue (config/fristen.yaml). Never by a model.

Each rule names its legal source. A deadline that ends on a Saturday, Sunday or public holiday moves to the next
working day (§ 108 Abs. 3 AO), using the holidays of the tax office's state. Every computed deadline has a stable key
(e.g. "ustva:3:2026-11"); the owner's decisions about it (done, dropped, extended with a reason) are stored under that
key in `frist_status`. Nothing else is stored, so a change in the master data changes the deadlines at once.

What is NOT computed, on purpose, because the rule depends on facts the cockpit does not have yet:
- payroll tax returns (a minijob is assumed to pay the 2 % flat tax through the Minijob-Zentrale; its dates are
  computed when the tax account lists "Minijob"), capital gains tax on distributions, land tax instalments;
- notice and option periods of leases: lease-desk's calculator owns them (milestone 2 shows only the fixed end);
- the longer deadline with a tax adviser: the tax accounts prepared here are assumed to file without one. An
  individual extension granted by the tax office is entered as "verschoben auf" with its reason.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

import yaml

from . import audit, feiertage, paths
from . import db as DB
from . import stammdaten as S

STEUERARTEN = {"ust": "USt", "kst": "KSt", "gewst": "GewSt", "feststellung": "Feststellung", "est": "ESt",
               "minijob": "Minijob"}
JAHRESERKLAERUNGEN = ("ust", "kst", "gewst", "feststellung", "est")
ZIELTAG_DEFAULT = 3


@dataclass
class Frist:
    schluessel: str
    regel: str
    titel: str
    datum: date                         # the legal deadline after the shift (or the owner's extension)
    datum_gesetzlich: date              # before the shift
    rechtsquelle: str
    empfehlung: str
    zieltermin: Optional[date] = None   # internal target, earlier than the deadline
    bezug: str = ""                     # e.g. "GBR-HK"
    link: str = ""
    land: str = "unklar"
    hinweis: str = ""
    status: str = "offen"
    grund: str = ""
    verschoben: bool = False
    art: str = "frist"                  # frist | info
    extra: dict = field(default_factory=dict)

    @property
    def verschiebung(self) -> str:
        if self.verschoben:
            return f"verlängert: {self.grund}" if self.grund else "verlängert"
        if self.datum != self.datum_gesetzlich:
            return f"verschoben vom {self.datum_gesetzlich.strftime('%d.%m.%Y')} (Wochenende/Feiertag)"
        return ""


def katalog() -> dict:
    with open(paths.PKG_DIR / "config" / "fristen.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def steuerarten(raw: Optional[str]) -> set[str]:
    out = set()
    for tok in (raw or "").replace(";", ",").replace("/", ",").split(","):
        t = tok.strip().lower().replace("-", "").replace(" ", "")
        if t in STEUERARTEN:
            out.add(t)
    return out


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _zieltag(con) -> int:
    r = con.execute("SELECT value_json FROM settings WHERE key='ustva_zieltag'").fetchone()
    try:
        v = int(r[0]) if r else ZIELTAG_DEFAULT
    except (TypeError, ValueError):
        v = ZIELTAG_DEFAULT
    return v if 1 <= v <= 9 else ZIELTAG_DEFAULT


def berechnen(con, von: date, bis: date) -> list[Frist]:
    """All deadlines with a legal date between `von` and `bis` (inclusive), with the owner's decisions applied."""
    kat = katalog()
    zieltag = _zieltag(con)
    out: list[Frist] = []
    konten = con.execute("SELECT s.*, r.kuerzel, r.art AS rt_art FROM steuerkonto s "
                         "JOIN rechtstraeger r ON r.id=s.rechtstraeger_id "
                         "WHERE s.archiviert_am IS NULL AND r.archiviert_am IS NULL").fetchall()
    for k in konten:
        land = k["land"] or "unklar"
        arten = steuerarten(k["steuerarten"])
        link = f"/e/steuerkonto/{k['id']}"
        land_hint = "" if land != "unklar" else "Land des Finanzamts unklar: nur bundesweite Feiertage berücksichtigt"
        # monthly / quarterly VAT returns
        if "ust" in arten and k["ust_zeitraum"] in ("monat", "quartal"):
            r = kat["ustva"]
            step = 1 if k["ust_zeitraum"] == "monat" else 3
            dfv = k["dauerfrist"] == "ja"
            start = date(von.year - 1, 1, 1)
            p = start
            while p <= bis:
                if step == 3 and p.month not in (1, 4, 7, 10):
                    p = _add_months(p, 1)
                    continue
                ende_zeitraum = _add_months(p, step) - timedelta(days=1)
                faellig_monat = _add_months(ende_zeitraum, 2 if dfv else 1)
                gesetzlich = faellig_monat.replace(day=10)
                if von <= gesetzlich <= bis:
                    datum = feiertage.naechster_werktag(gesetzlich, land)
                    ziel = feiertage.voriger_werktag(faellig_monat.replace(day=zieltag), land)
                    zr = p.strftime("%m/%Y") if step == 1 else f"Q{(p.month - 1) // 3 + 1}/{p.year}"
                    out.append(Frist(f"ustva:{k['id']}:{p.strftime('%Y-%m')}", "ustva",
                                     f"UStVA {zr} · {k['kuerzel']}", datum, gesetzlich,
                                     r["rechtsquelle"] + ("; " + r["rechtsquelle_dfv"] if dfv else ""),
                                     r["empfehlung"], ziel if ziel < datum else None, k["kuerzel"], link, land,
                                     land_hint))
                p = _add_months(p, step)
            if dfv and k["ust_zeitraum"] == "monat":
                r = kat["sondervorauszahlung"]
                for jahr in range(von.year, bis.year + 2):
                    gesetzlich = date(jahr, 2, 10)
                    if von <= gesetzlich <= bis:
                        out.append(Frist(f"svz:{k['id']}:{jahr}", "sondervorauszahlung",
                                         f"Dauerfristverlängerung und Sondervorauszahlung {jahr} · {k['kuerzel']}",
                                         feiertage.naechster_werktag(gesetzlich, land), gesetzlich, r["rechtsquelle"],
                                         r["empfehlung"], None, k["kuerzel"], link, land, land_hint))
        # annual returns: seven months after the year (§ 149 Abs. 2 AO)
        r = kat["jahreserklaerung"]
        for art in sorted(arten & set(JAHRESERKLAERUNGEN)):
            for jahr in range(von.year - 2, bis.year + 1):
                gesetzlich = date(jahr + 1, 7, 31)
                if von <= gesetzlich <= bis:
                    name = r["namen"][art]
                    out.append(Frist(f"jahr:{k['id']}:{art}:{jahr}", "jahreserklaerung",
                                     f"{name} {jahr} · {k['kuerzel']}", feiertage.naechster_werktag(gesetzlich, land),
                                     gesetzlich, r["rechtsquelle"], r["empfehlung"], None, k["kuerzel"], link, land,
                                     land_hint))
        # a commercial minijob: monthly report and payment to the Minijob-Zentrale, yearly reports in February.
        # Its bank days (NRW holidays, 24.12. and 31.12.) apply, not the tax office's state.
        if "minijob" in arten:
            rz, rn, rj = kat["minijob_zahlung"], kat["minijob_nachweis"], kat["minijob_jahresmeldung"]
            m = date(von.year, von.month, 1)
            while m <= bis:
                zahlung = feiertage.letzter_sv_bankarbeitstag(m.year, m.month, 3)
                nachweis = feiertage.letzter_sv_bankarbeitstag(m.year, m.month, 5) - timedelta(days=1)
                for teil, d, r in (("nachweis", nachweis, rn), ("zahlung", zahlung, rz)):
                    if von <= d <= bis:
                        titel = "Beitragsnachweis" if teil == "nachweis" else "Beiträge zahlen"
                        out.append(Frist(f"minijob:{k['id']}:{m.strftime('%Y-%m')}:{teil}", f"minijob_{teil}",
                                         f"Minijob: {titel} {m.strftime('%m/%Y')} · {k['kuerzel']}", d, d,
                                         r["rechtsquelle"], r["empfehlung"], None, k["kuerzel"], link,
                                         hinweis=r["hinweis"]))
                m = _add_months(m, 1)
            for jahr in range(von.year, bis.year + 1):
                for tag, titel in ((15, "Jahresmeldung"), (16, "UV-Jahresmeldung")):
                    d = date(jahr, 2, tag)
                    if von <= d <= bis:
                        out.append(Frist(f"minijob:{k['id']}:{jahr - 1}:{'uv' if tag == 16 else 'jahr'}",
                                         "minijob_jahresmeldung", f"Minijob: {titel} {jahr - 1} · {k['kuerzel']}",
                                         d, d, rj["rechtsquelle"], rj["empfehlung"], None, k["kuerzel"], link,
                                         hinweis=rj["hinweis"]))
    # disclosure of the annual accounts of a GmbH (§ 325 HGB): no weekend shift is applied, see the catalogue
    r = kat["offenlegung"]
    for g in con.execute("SELECT id, kuerzel FROM rechtstraeger WHERE art='gmbh' AND archiviert_am IS NULL"):
        for jahr in range(von.year - 2, bis.year + 1):
            gesetzlich = date(jahr + 1, 12, 31)
            if von <= gesetzlich <= bis:
                out.append(Frist(f"offenlegung:{g['id']}:{jahr}", "offenlegung",
                                 f"Offenlegung Jahresabschluss {jahr} · {g['kuerzel']}", gesetzlich, gesetzlich,
                                 r["rechtsquelle"], r["empfehlung"], None, g["kuerzel"],
                                 f"/e/rechtstraeger/{g['id']}", hinweis=r.get("hinweis", "")))
    # leases: end of the fixed term, and new rents from a date on (information, not a legal deadline)
    r_ende, r_stufe = kat["vertragsende"], kat["mietstufe"]
    for v in con.execute("SELECT id, kuerzel, ende FROM vertrag WHERE archiviert_am IS NULL AND ende IS NOT NULL"):
        d = date.fromisoformat(v["ende"])
        if von <= d <= bis:
            out.append(Frist(f"vertragsende:{v['id']}", "vertragsende", f"Ende der festen Laufzeit · {v['kuerzel']}",
                             d, d, r_ende["rechtsquelle"], r_ende["empfehlung"], None, v["kuerzel"],
                             f"/vertraege/{v['id']}", art="info"))
    for b in con.execute("SELECT b.id, b.gueltig_ab, b.nettomiete_cent, v.id AS vid, v.kuerzel, v.beginn "
                         "FROM vertragsbedingung b JOIN vertrag v ON v.id=b.vertrag_id "
                         "WHERE b.storniert_am IS NULL AND v.archiviert_am IS NULL AND b.gueltig_ab IS NOT NULL"):
        d = date.fromisoformat(b["gueltig_ab"])
        if von <= d <= bis and b["gueltig_ab"] != b["beginn"]:
            out.append(Frist(f"mietstufe:{b['id']}", "mietstufe", f"Neue Miete ab heute · {b['kuerzel']}", d, d,
                             r_stufe["rechtsquelle"], r_stufe["empfehlung"], None, b["kuerzel"],
                             f"/vertraege/{b['vid']}", art="info"))
    _apply_status(con, out)
    return sorted(out, key=lambda f: (f.datum, f.titel))


def _apply_status(con, fristen: list[Frist]) -> None:
    st = {r["schluessel"]: dict(r) for r in con.execute("SELECT * FROM frist_status")}
    for f in fristen:
        s = st.get(f.schluessel)
        if not s:
            continue
        f.status = s["status"]
        f.grund = s["grund"] or ""
        if s["verschoben_auf"]:
            f.datum = date.fromisoformat(s["verschoben_auf"])
            f.verschoben = True
            if f.zieltermin and f.zieltermin >= f.datum:
                f.zieltermin = None


def setzen(con, schluessel: str, status: str, grund: str = "", verschoben_auf: str = "",
           actor: str = audit.OWNER) -> None:
    """Mark a deadline done or dropped, reopen it, or extend it to a later date with a reason."""
    if status not in ("offen", "erledigt", "entfallen"):
        raise S.Invalid({"status": "unbekannter Wert"})
    neu = None
    if verschoben_auf:
        try:
            neu = S.parse_date(verschoben_auf)
        except ValueError:
            raise S.Invalid({"verschoben_auf": "kein gültiges Datum"})
        if not grund.strip():
            raise S.Invalid({"grund": "eine Verlängerung braucht einen Grund (z. B. Bescheid vom …)"})
    if status == "entfallen" and not grund.strip():
        raise S.Invalid({"grund": "bitte angeben, warum die Frist entfällt"})
    before = con.execute("SELECT * FROM frist_status WHERE schluessel=?", (schluessel,)).fetchone()
    old_verschoben = before["verschoben_auf"] if before else None
    with DB.tx(con):
        con.execute("INSERT INTO frist_status(schluessel, status, verschoben_auf, grund, erledigt_am, updated_at) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(schluessel) DO UPDATE SET status=excluded.status, "
                    "verschoben_auf=excluded.verschoben_auf, grund=excluded.grund, erledigt_am=excluded.erledigt_am, "
                    "updated_at=excluded.updated_at",
                    (schluessel, status, neu or old_verschoben, grund.strip() or (before["grund"] if before else None),
                     date.today().isoformat() if status == "erledigt" else None, DB.now_utc()))
        audit.log(con, "frist", actor=actor, tbl="frist_status", note=schluessel,
                  before=dict(before) if before else None,
                  after={"status": status, "verschoben_auf": neu or old_verschoben, "grund": grund.strip() or None})


# ── everything with a date: deadlines, appointments, tasks ──────────────────────────────────────────────────────────

@dataclass
class Eintrag:
    datum: date
    titel: str
    art: str                    # frist | info | termin | aufgabe
    link: str
    frist: Optional[Frist] = None
    zusatz: str = ""
    ueberfaellig: bool = False


def verfolgt_ab(con) -> date:
    """Deadlines before this day are not tracked: the cockpit cannot know they were met, and calling them overdue
    would bury the real ones. Default: the day the data folder was set up. The owner can change it on "Betrieb"."""
    r = con.execute("SELECT value_json FROM settings WHERE key='fristen_ab'").fetchone()
    if r:
        try:
            return date.fromisoformat(json.loads(r[0]))
        except (ValueError, TypeError):
            pass
    r = con.execute("SELECT min(at) FROM protokoll WHERE action='init_data'").fetchone()
    return date.fromisoformat(r[0][:10]) if r and r[0] else date.today()


def kalender(con, von: date, bis: date, heute: Optional[date] = None, offen_nur: bool = False,
             vor_start: bool = False) -> list[Eintrag]:
    """Deadlines, appointments and tasks between `von` and `bis`, plus open deadlines that are overdue. With
    `vor_start`, also the deadlines from before tracking started (to enter an extension or mark them done)."""
    heute = heute or date.today()
    start = verfolgt_ab(con)
    out = []
    for f in berechnen(con, von - timedelta(days=400), bis):
        if f.datum_gesetzlich < start and not f.verschoben and not vor_start:
            continue
        if f.status != "offen" and (offen_nur or f.datum < von):
            continue
        if f.datum < von and not (f.status == "offen" and f.art == "frist"):
            continue
        if f.datum > bis:
            continue
        out.append(Eintrag(f.datum, f.titel, f.art, f.link, f, ueberfaellig=f.status == "offen" and f.datum < heute
                           and f.art == "frist"))
    for t in con.execute("SELECT * FROM termin WHERE archiviert_am IS NULL AND datum BETWEEN ? AND ?",
                         (von.isoformat(), bis.isoformat())):
        out.append(Eintrag(date.fromisoformat(t["datum"]), t["titel"], "termin", f"/e/termin/{t['id']}",
                           zusatz=" ".join(x for x in (t["uhrzeit"], t["ort"]) if x)))
    for a in con.execute("SELECT * FROM aufgabe WHERE archiviert_am IS NULL AND status='offen' AND faellig_am IS NOT "
                         "NULL AND faellig_am <= ?", (bis.isoformat(),)):
        d = date.fromisoformat(a["faellig_am"])
        if d >= von or d < heute:
            out.append(Eintrag(d, a["titel"], "aufgabe", f"/e/aufgabe/{a['id']}", ueberfaellig=d < heute))
    return sorted(out, key=lambda e: (e.datum, {"frist": 0, "aufgabe": 1, "termin": 2, "info": 3}[e.art], e.titel))


def hinweise(con) -> list[S.Hinweis]:
    out = []
    for k in con.execute("SELECT s.id, s.steuerarten, s.ust_zeitraum, s.land, r.kuerzel FROM steuerkonto s JOIN "
                         "rechtstraeger r ON r.id=s.rechtstraeger_id WHERE s.archiviert_am IS NULL"):
        link = f"/e/steuerkonto/{k['id']}"
        if not steuerarten(k["steuerarten"]):
            out.append(S.Hinweis(f"{k['kuerzel']}: Steuerarten unklar, daher keine Steuerfristen berechnet", link))
        if "ust" in steuerarten(k["steuerarten"]) and k["ust_zeitraum"] == "unklar":
            out.append(S.Hinweis(f"{k['kuerzel']}: USt-Voranmeldungszeitraum unklar, keine UStVA-Fristen", link))
        if k["land"] == "unklar":
            out.append(S.Hinweis(f"{k['kuerzel']}: Land des Finanzamts unklar (Feiertage für Fristen)", link, "info"))
    return out


# ── iCalendar export ───────────────────────────────────────────────────────────────────────────────────────────────

def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics(eintraege: list[Eintrag], stamp: str) -> str:
    """All-day events with title only: no amounts, no notes, nothing from documents."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//property-cockpit//DE", "CALSCALE:GREGORIAN",
             "X-WR-CALNAME:Cockpit"]
    for e in eintraege:
        uid = (e.frist.schluessel if e.frist else f"{e.art}:{e.link}").replace("/", "-")
        nxt = e.datum + timedelta(days=1)
        lines += ["BEGIN:VEVENT", f"UID:{_ics_text(uid)}@cockpit", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{e.datum.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{nxt.strftime('%Y%m%d')}",
                  f"SUMMARY:{_ics_text(e.titel)}"]
        if e.frist and e.frist.zieltermin:
            lines.append(f"DESCRIPTION:{_ics_text('Interner Zieltermin: ' + e.frist.zieltermin.strftime('%d.%m.%Y'))}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
