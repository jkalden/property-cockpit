"""Overview (milestone 11): key figures per property and the monthly rent inflow, computed in code from the data the
owner has confirmed. A figure that rests on something unconfirmed or unclear carries a mark with the reason; nothing
is estimated to fill a gap (no automatic valuation, no assumed floor area).

Figures per property:
- units, floor area (sum of the units; "unklar" if any unit has none), units let this month / empty;
- target rent this month (sum of the leases' targets; a lease with an unclear target is named, not counted);
- received in the last 12 months (confirmed assignments and the owner's "received" answers, by payment day or rent
  month), arrears over the same months (from rent control);
- net rent per m² (net rent of the let units / their area; only where both are known);
- gross yield: annual net rent by the current lease terms (month × 12) / the owner's latest value of the property;
  only where every running lease has a known net rent and a value exists (objektwerte.py);
- maintenance per m² and year: paid receipts of the property whose category the owner assigned to "Erhaltungsaufwand"
  (`kategorie_zeile`), without deductible input tax; receipts without payment day, without assignment or with the
  input tax still open are named, not counted;
- per lease: end of the fixed term and the full months left, and the next rent change (a future term row, or what
  the adjustment clause says; an index rent is not computed).

People side by side (`personen`): look-through share of each property's value (no loans, they are not recorded),
income as in the person's annual overview (erklaerungen.person_uebersicht) and the tax assessed as the owner entered
it from the notice. The cockpit computes no income tax.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from . import buecher as B
from . import mieten as M
from . import objektwerte as W
from . import stammdaten as S
from . import vertraege as V


@dataclass
class Objektzahlen:
    objekt: dict
    einheiten: int
    flaeche_m2: Optional[Decimal]
    vermietet: int
    leer: list[str]
    soll_monat_cent: int
    erhalten_12_cent: int
    rueckstand_cent: int
    netto_je_m2_cent: Optional[int]
    vertraege: list[dict] = field(default_factory=list)
    vorbehalte: list[str] = field(default_factory=list)
    wert: Optional[dict] = None                       # the owner's latest value on or before today
    jahresmiete_cent: Optional[int] = None            # net rent of the running leases × 12
    bruttorendite: Optional[Decimal] = None           # percent, two decimals
    instandhaltung: Optional[dict] = None             # last full year, see instandhaltung()


def _rest_monate(heute: date, ende: str) -> int:
    e = date.fromisoformat(ende)
    n = (e.year - heute.year) * 12 + e.month - heute.month - (1 if e.day < heute.day else 0)
    return max(n, 0)


def naechste_anpassung(con, vid: int, heute: date) -> str:
    """The next rent change of a lease, as text: a future term row, or what the adjustment clause says."""
    r = con.execute("SELECT * FROM vertragsbedingung WHERE vertrag_id=? AND storniert_am IS NULL AND gueltig_ab > ? "
                    "ORDER BY gueltig_ab, id LIMIT 1", (vid, heute.isoformat())).fetchone()
    if r is not None:
        betrag = V.euro(r["nettomiete_cent"]) if r["nettomiete_cent"] is not None else "Nettomiete unklar"
        return f"ab {r['gueltig_ab']}: {betrag}" + ("" if r["status"] == "bestaetigt" else " (unbestätigt)")
    b = V.bedingung_am(con, vid, heute.isoformat())
    art = b["anpassung"] if b else "unklar"
    return {"keine": "keine vereinbart", "staffel": "Staffelmiete, keine weitere Stufe eingetragen",
            "index": "Indexmiete: Anpassung auf Verlangen, nicht berechnet",
            "sonstige": "sonstige Regel, siehe Vertrag"}.get(art, "unklar")


def instandhaltung(con, oid: int, jahr: int, flaeche: Optional[Decimal]) -> dict:
    """Maintenance of a property in a year: paid receipts whose category the owner assigned to "erhaltung", without
    the deductible input tax. What cannot be counted is named. Reads the books as they are: callers bring them up
    to date first (buecher.ableiten; objekte() does)."""
    zuordnung = {r["kategorie"].lower(): r["posten"] for r in con.execute("SELECT * FROM kategorie_zeile")}
    summe, anzahl, vorbehalte = 0, 0, []
    ohne_zuordnung, ohne_zahltag, vst_offen = set(), 0, 0
    for b in con.execute("SELECT * FROM buchung WHERE storniert_am IS NULL AND quelle='beleg' AND art='ausgabe' AND "
                         "objekt_id=?", (oid,)):
        if b["datum_art"] != "zahlung":
            if (b["rechnungsdatum"] or "")[:4] == str(jahr):
                ohne_zahltag += 1
            continue
        if (b["datum"] or "")[:4] != str(jahr):
            continue
        kat = (b["kategorie"] or "").strip()
        posten = zuordnung.get(kat.lower())
        if posten is None:
            ohne_zuordnung.add(kat or "(ohne)")
            continue
        if posten != "erhaltung":
            continue
        if b["steuer"] == "vst" and b["vst_abziehbar_cent"] is None:
            vst_offen += 1
            continue
        summe += -b["brutto_cent"] - (b["vst_abziehbar_cent"] or 0)
        anzahl += 1
    if ohne_zuordnung:
        vorbehalte.append("Kategorie ohne Zuordnung, nicht gezählt: " + ", ".join(sorted(ohne_zuordnung)))
    if ohne_zahltag:
        vorbehalte.append(f"{ohne_zahltag} Beleg(e) ohne Zahltag, nicht gezählt")
    if vst_offen:
        vorbehalte.append(f"{vst_offen} Beleg(e) mit offenem Vorsteuer-Abzug, nicht gezählt")
    je_m2 = B.runden(Decimal(summe) / flaeche) if flaeche else None
    if not flaeche:
        vorbehalte.append("je m² nicht berechenbar (Fläche unklar)")
    return {"jahr": jahr, "cent": summe, "anzahl": anzahl, "je_m2_cent": je_m2, "vorbehalte": vorbehalte}


def _dec(s) -> Optional[Decimal]:
    try:
        return Decimal(str(s).replace(",", ".")) if s not in (None, "") else None
    except Exception:
        return None


def objekte(con, heute: Optional[date] = None, ableiten: bool = True) -> list[Objektzahlen]:
    """`ableiten=False` on a read-only connection (Frag Claude): the caller brought the books up to date before."""
    heute = heute or date.today()
    monat = heute.strftime("%Y-%m")
    if ableiten:
        B.ableiten(con)
    miet = {r["v"]["id"]: r for r in M.uebersicht(con, monat, 12, heute)}
    out = []
    for o in con.execute("SELECT * FROM objekt WHERE archiviert_am IS NULL ORDER BY kuerzel"):
        o = dict(o)
        vorbehalte = []
        if o["status"] != "bestaetigt":
            vorbehalte.append("Objekt in den Stammdaten noch nicht bestätigt")
        einheiten = [dict(e) for e in con.execute("SELECT * FROM einheit WHERE objekt_id=? AND archiviert_am IS NULL "
                                                  "ORDER BY kuerzel", (o["id"],))]
        flaechen = [_dec(e["flaeche_m2"]) for e in einheiten]
        flaeche = sum(flaechen) if einheiten and all(f is not None for f in flaechen) else None
        if einheiten and flaeche is None:
            vorbehalte.append("Fläche nicht bei allen Einheiten eingetragen")
        if any(e["status"] != "bestaetigt" for e in einheiten):
            vorbehalte.append("Einheiten noch nicht bestätigt")
        vertraege, vermietete, soll = [], set(), 0
        netto, netto_flaeche, netto_ok = 0, Decimal(0), True
        jahresmiete: Optional[int] = 0
        for v in V.liste(con):
            if B._objekt_von_vertrag(con, v["id"]) != o["id"] or not M._laeuft(v, monat):
                continue
            ein = [r[0] for r in con.execute("SELECT einheit_id FROM vertrag_einheit WHERE vertrag_id=?", (v["id"],))]
            vermietete.update(ein)
            s = M.soll(con, v["id"], monat)
            b = V.bedingung_am(con, v["id"], f"{monat}-01")
            if s.klar:
                soll += s.betrag_cent
            else:
                vorbehalte.append(f"{v['kuerzel']}: Soll unklar ({s.grund}), nicht mitgezählt")
            if v["status"] != "bestaetigt":
                vorbehalte.append(f"{v['kuerzel']}: Vertrag noch nicht bestätigt")
            fl = [_dec(e["flaeche_m2"]) for e in einheiten if e["id"] in ein]
            if b and b["nettomiete_cent"] is not None and fl and all(f is not None for f in fl):
                netto += b["nettomiete_cent"]
                netto_flaeche += sum(fl)
            else:
                netto_ok = False
            if b and b["nettomiete_cent"] is not None and jahresmiete is not None:
                jahresmiete += b["nettomiete_cent"] * 12
            else:
                jahresmiete = None
            r = miet.get(v["id"])
            vertraege.append({"v": v, "soll": s, "rueckstand_cent": r["rueckstand_cent"] if r else 0,
                              "ende": v["ende"], "rest_monate": _rest_monate(heute, v["ende"]) if v["ende"] else None,
                              "anpassung": naechste_anpassung(con, v["id"], heute)})
        erhalten = 0
        von = M.monat_add(monat, -11)
        for b in B.liste(con):
            if b["objekt_id"] != o["id"] or b["quelle"] not in ("miete", "miete_abfrage"):
                continue
            m = (b["datum"] or f"{b['mietmonat']}-01")[:7]
            if von <= m <= monat:
                erhalten += b["brutto_cent"]
        je_m2 = None
        if netto_ok and netto_flaeche > 0:
            je_m2 = B.runden(Decimal(netto) / netto_flaeche)
        elif vertraege:
            vorbehalte.append("Miete je m² nicht berechenbar (Nettomiete oder Fläche fehlt)")
        wert = W.wertansatz_am(con, o["id"], heute.isoformat())
        rendite = None
        if jahresmiete is None:
            vorbehalte.append("Jahresnettomiete nicht berechenbar (Nettomiete eines laufenden Vertrags unklar)")
        elif wert is not None:
            rendite = (Decimal(jahresmiete) * 100 / wert["wert_cent"]).quantize(Decimal("0.01"))
        out.append(Objektzahlen(o, len(einheiten), flaeche, len(vermietete),
                                [e["kuerzel"] for e in einheiten if e["id"] not in vermietete], soll, erhalten,
                                sum(x["rueckstand_cent"] for x in vertraege), je_m2, vertraege, vorbehalte,
                                wert, jahresmiete, rendite, instandhaltung(con, o["id"], heute.year - 1, flaeche)))
    return out


def laufzeiten(zahlen: list[Objektzahlen]) -> list[dict]:
    """All running leases across properties, soonest end first; leases without an end date last."""
    rows = [dict(x, objekt=z.objekt["kuerzel"]) for z in zahlen for x in z.vertraege]
    return sorted(rows, key=lambda r: (r["ende"] is None, r["ende"] or "", r["v"]["kuerzel"]))


# ── people side by side ────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Person:
    rt: dict
    werte: list[dict]                      # {"objekt", "anteil", "wert", "cent"} per property held (look-through)
    vermoegen_cent: int                    # sum of the known parts
    vermoegen_vollstaendig: bool
    einkuenfte: list                       # erklaerungen.Einkunft
    einkuenfte_cent: Optional[int]         # None if any part is missing
    steuer: Optional[dict]                 # the owner's entry from the tax notice
    offen: list = field(default_factory=list)


def personen(con, jahr: int, heute: Optional[date] = None) -> list[Person]:
    from . import erklaerungen as E
    heute = heute or date.today()
    tag = heute.isoformat()
    anteile = S.anteile(con, tag)
    objekte = {r["id"]: dict(r) for r in con.execute("SELECT id, kuerzel FROM objekt WHERE archiviert_am IS NULL")}
    out = []
    for p in con.execute("SELECT * FROM rechtstraeger WHERE art='person' AND archiviert_am IS NULL ORDER BY kuerzel"):
        p = dict(p)
        werte, summe, voll = [], 0, True
        for oid, liste in anteile.items():
            a = next((x for x in liste if x.halter_id == p["id"]), None)
            if a is None:
                continue
            w = W.wertansatz_am(con, oid, tag)
            cent = None
            if a.anteil is not None and w is not None:
                cent = B.runden(Decimal(w["wert_cent"]) * a.anteil / 100)
                summe += cent
            else:
                voll = False
            werte.append({"objekt": objekte[oid]["kuerzel"], "objekt_id": oid, "anteil": a.anteil,
                          "pfad": a.pfad, "wert": w, "cent": cent})
        eink, offen = E.person_uebersicht(con, p["id"], jahr)
        eink_summe = None if any(e.cent is None for e in eink) else sum(e.cent for e in eink)
        steuer = E.angabe(con, p["id"], None, jahr, "est_festgesetzt")
        out.append(Person(p, werte, summe, voll, eink, eink_summe, steuer, offen))
    return out


def verlauf(con, bis_monat: str, anzahl: int = 12, objekt_id: Optional[int] = None) -> list[tuple[str, int]]:
    """Rent received per month (payment day, or the rent month where the owner answered "received")."""
    B.ableiten(con)
    monate = M.monate(bis_monat, anzahl)
    summe = {m: 0 for m in monate}
    for b in B.liste(con):
        if b["quelle"] not in ("miete", "miete_abfrage") or (objekt_id and b["objekt_id"] != objekt_id):
            continue
        m = (b["datum"] or f"{b['mietmonat']}-01")[:7]
        if m in summe:
            summe[m] += b["brutto_cent"]
    return [(m, summe[m]) for m in monate]


def balken(reihe: list[tuple[str, int]], breite: int = 640, hoehe: int = 180) -> dict:
    """Geometry for a server-rendered SVG bar chart (no JavaScript): thin bars with a 2 px gap, a zero baseline,
    three recessive grid lines with labels, a native tooltip per bar. Returns plain numbers for the template."""
    links, unten, oben = 64, 24, 8
    plot_w, plot_h = breite - links - 8, hoehe - unten - oben
    hoechster = max([c for _, c in reihe] + [0])
    schritt = _schritt(hoechster)
    skala = schritt * 3 or 1
    n = len(reihe) or 1
    slot = plot_w / n
    bw = max(2.0, min(slot - 2, 24.0))                  # thin marks: at most 24 px, at least a 2 px gap
    bars = []
    for i, (m, c) in enumerate(reihe):
        h = (max(c, 0) / skala) * plot_h
        x = links + i * slot + (slot - bw) / 2
        bars.append({"x": round(x, 1), "y": round(oben + plot_h - h, 1), "w": round(bw, 1), "h": round(h, 1),
                     "fuss": round(min(h, 4.0), 1), "slot_x": round(links + i * slot, 1), "slot_w": round(slot, 1),
                     "monat": m, "cent": c, "label": m[5:7] + "/" + m[2:4]})
    gitter = [{"y": round(oben + plot_h - (k * schritt / skala) * plot_h, 1), "cent": k * schritt} for k in (1, 2, 3)]
    return {"breite": breite, "hoehe": hoehe, "links": links, "basis": oben + plot_h, "bars": bars, "gitter": gitter,
            "rechts": breite - 8}


def _schritt(hoechster: int) -> int:
    """A round grid step (in cents) so that three steps cover the highest bar."""
    if hoechster <= 0:
        return 100000
    roh = hoechster / 3
    basis = 10 ** (len(str(int(roh))) - 1)
    for f in (1, 2, 2.5, 5, 10):
        if f * basis >= roh:
            return int(f * basis)
    return int(10 * basis)
