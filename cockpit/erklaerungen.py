"""Annual worksheets (milestone 10): the figures for the annual returns, line by line, with the bookings behind each,
for the owner to type into Mein ELSTER. The cockpit prepares; it does not advise and files nothing.

This module computes the form-independent "Posten" of one entity (and property) and year. Which form line a Posten
goes to is in config/erklaerungen.yaml, one catalog per form and year, each with its official source; a year without a
catalog gets no worksheet.

Where the cockpit stops and asks (Grundregel 1 and 7):
- anything that needs a tax judgment: depreciation (AfA), whether an expense category is maintenance or something
  else, how much VAT was paid to or refunded by the tax office in the year. These are the owner's answers
  (`steuer_angabe`, `kategorie_zeile`), kept with reason and date;
- receipts without a payment day: income tax counts an expense in the year it is PAID (§ 11 EStG); until the owner
  sets the day, the receipt is an open point and not counted;
- the split to partners: only from holdings valid for the WHOLE year with quotes that add up to 100 %; a change
  during the year or an unknown quote is a question, never a pro-rata guess.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Optional

import yaml

from . import audit, paths
from . import buecher as B
from . import db as DB
from . import stammdaten as S
from . import vertraege as V

# Posten a receipt category can be assigned to by the owner (shown as choices; the form lines come from the catalog).
WERBUNGSKOSTEN = (("erhaltung", "Erhaltungsaufwand (im Jahr voll abziehbar)"), ("schuldzinsen", "Schuldzinsen"),
                  ("umgelegt", "auf Mieter umgelegte Kosten (z. B. Grundsteuer, Versicherung, Müll)"),
                  ("nicht_umgelegt", "nicht umgelegte Kosten (z. B. Verwaltung, Kontoführung)"),
                  ("sonstige_wk", "sonstige Werbungskosten"),
                  ("keine", "keine Werbungskosten (privat, Anschaffung oder Herstellung …)"))
# Amounts the owner enters per entity, property and year.
ANGABEN = {"afa": "Absetzung für Abnutzung (AfA)",
           "ust_an_fa": "an das Finanzamt gezahlte Umsatzsteuer (im Jahr abgeflossen)",
           "ust_vom_fa": "vom Finanzamt erstattete Umsatzsteuer (im Jahr zugeflossen)"}
# Amounts a PERSON enters per year, for the overview only (not part of any worksheet). The cockpit computes no
# income tax; this is the figure from the notice, as the owner reads it.
PERSON_BETRAEGE = {"est_festgesetzt": "festgesetzte Steuer laut Einkommensteuerbescheid (Summe aller Beträge)"}


@dataclass
class Posten:
    schluessel: str
    text: str
    wert_cent: Optional[int]
    belege: list[dict] = field(default_factory=list)     # {"typ", "ref", "text", "cent"}
    erlaeuterung: str = ""


@dataclass
class Jahreswerte:
    rechtstraeger_id: int
    objekt_id: Optional[int]
    jahr: int
    posten: dict[str, Posten]
    offen: list[S.Hinweis]


def angabe(con, rt: int, objekt_id: Optional[int], jahr: int, schluessel: str) -> Optional[dict]:
    r = con.execute("SELECT * FROM steuer_angabe WHERE rechtstraeger_id=? AND objekt_id IS ? AND jahr=? AND "
                    "schluessel=? ORDER BY id DESC LIMIT 1", (rt, objekt_id, jahr, schluessel)).fetchone()
    return dict(r) if r else None


def angabe_setzen(con, rt: int, objekt_id: Optional[int], jahr: int, schluessel: str, betrag: str, begruendung: str,
                  actor: str = audit.OWNER) -> None:
    errors = {}
    if schluessel not in ANGABEN and schluessel not in PERSON_BETRAEGE:
        errors["schluessel"] = "unbekannt"
    if schluessel in PERSON_BETRAEGE:
        art = con.execute("SELECT art FROM rechtstraeger WHERE id=?", (rt,)).fetchone()
        if art is None or art[0] != "person":
            errors["rechtstraeger_id"] = "gilt nur für Personen"
        objekt_id = None
    try:
        cent = V.cent(betrag, "betrag")
    except S.Invalid as e:
        errors.update(e.errors)
        cent = None
    if cent is None and "betrag" not in errors:
        errors["betrag"] = "Betrag nötig (0 eintragen, wenn es keinen gibt)"
    if not (begruendung or "").strip():
        errors["begruendung"] = "bitte begründen (Quelle, Rechenweg oder Beleg)"
    if errors:
        raise S.Invalid(errors)
    with DB.tx(con):
        con.execute("INSERT INTO steuer_angabe(rechtstraeger_id, objekt_id, jahr, schluessel, wert_cent, begruendung, "
                    "created_at) VALUES (?,?,?,?,?,?,?)", (rt, objekt_id, jahr, schluessel, cent, begruendung.strip(),
                                                           DB.now_utc()))
        audit.log(con, "steuer_angabe", actor=actor, tbl="rechtstraeger", row_id=rt,
                  after={"objekt_id": objekt_id, "jahr": jahr, "schluessel": schluessel, "wert_cent": cent,
                         "begruendung": begruendung.strip()})


def kategorie_zuordnen(con, kategorie: str, posten: str, begruendung: str = "", actor: str = audit.OWNER) -> None:
    if not (kategorie or "").strip():
        raise S.Invalid({"kategorie": "fehlt"})
    if posten not in dict(WERBUNGSKOSTEN):
        raise S.Invalid({"posten": "unbekannt"})
    with DB.tx(con):
        con.execute("INSERT OR REPLACE INTO kategorie_zeile(kategorie, posten, begruendung, created_at) VALUES "
                    "(?,?,?,?)", (kategorie.strip(), posten, begruendung.strip() or None, DB.now_utc()))
        audit.log(con, "kategorie_zeile", actor=actor, after={"kategorie": kategorie.strip(), "posten": posten})


def _jahr_der_buchung(b: dict) -> Optional[int]:
    tag = b["datum"] or (f"{b['mietmonat']}-01" if b["mietmonat"] else None)
    return int(tag[:4]) if tag else None


def _nebenkosten_anteil(con, b: dict) -> int:
    """The part of a rent payment that is service charges, in the ratio of the lease terms of that month (gross or
    net alike, since VAT applies to both)."""
    bed = V.bedingung_am(con, b["vertrag_id"], f"{b['mietmonat']}-01")
    if not bed or not bed["nebenkosten_cent"] or not (bed["nettomiete_cent"] or 0) + bed["nebenkosten_cent"]:
        return 0
    basis = b["netto_cent"] if b["netto_cent"] is not None else b["brutto_cent"]
    return B.runden(Decimal(basis) * bed["nebenkosten_cent"] / (bed["nettomiete_cent"] + bed["nebenkosten_cent"]))


def _wohnung(con, vertrag_id: int) -> Optional[bool]:
    arten = {r[0] for r in con.execute("SELECT e.art FROM vertrag_einheit ve JOIN einheit e ON e.id=ve.einheit_id "
                                       "WHERE ve.vertrag_id=?", (vertrag_id,))}
    if not arten or "unklar" in arten:
        return None
    if arten == {"wohnung"}:
        return True
    return False if "wohnung" not in arten else None


def jahreswerte(con, rt: int, objekt_id: Optional[int], jahr: int) -> Jahreswerte:
    """Income and expenses of one entity (and property, if given) for a year on the cash basis."""
    B.ableiten(con)
    offen: list[S.Hinweis] = []
    p = {k: Posten(k, t, 0) for k, t in (
        ("miete_wohnung", "Mieteinnahmen Wohnungen (ohne Umlagen)"),
        ("miete_andere", "Mieteinnahmen andere Räume (ohne Umlagen)"),
        ("umlagen", "Umlagen / Nebenkosten-Vorauszahlungen"),
        ("ust_vereinnahmt", "vereinnahmte Umsatzsteuer"),
        ("vorsteuer_gezahlt", "gezahlte Vorsteuer (Umsatzsteuer auf Ausgaben)"),
        *WERBUNGSKOSTEN)}
    zuordnung = {r["kategorie"].lower(): r["posten"] for r in con.execute("SELECT * FROM kategorie_zeile")}
    for b in B.liste(con, rechtstraeger_id=rt):
        if objekt_id is not None and b["objekt_id"] != objekt_id:
            continue
        if b["quelle"] in ("miete", "miete_abfrage"):
            if _jahr_der_buchung(b) != jahr:
                continue
            if b["steuer"] == "unklar":
                offen.append(S.Hinweis(f"{b['text']}: Umsatzsteuer im Vertrag unklar", f"/vertraege/{b['vertrag_id']}"))
                continue
            netto = b["netto_cent"]
            nk = _nebenkosten_anteil(con, b)
            w = _wohnung(con, b["vertrag_id"])
            if w is None:
                offen.append(S.Hinweis(f"{b['text']}: Art der Einheit (Wohnung oder andere Räume) unklar",
                                       f"/vertraege/{b['vertrag_id']}"))
                continue
            ziel = p["miete_wohnung" if w else "miete_andere"]
            hinweis = "" if b["datum_art"] == "zahlung" else " (Zahltag unbekannt, Mietmonat verwendet)"
            ziel.wert_cent += netto - nk
            ziel.belege.append({"typ": "buchung", "ref": b["id"], "text": b["text"] + hinweis, "cent": netto - nk})
            if nk:
                p["umlagen"].wert_cent += nk
                p["umlagen"].belege.append({"typ": "buchung", "ref": b["id"], "text": b["text"], "cent": nk})
            if b["ust_cent"]:
                p["ust_vereinnahmt"].wert_cent += b["ust_cent"]
                p["ust_vereinnahmt"].belege.append({"typ": "buchung", "ref": b["id"], "text": b["text"],
                                                    "cent": b["ust_cent"]})
        elif b["quelle"] == "beleg":
            jahr_rechnung = int((b["rechnungsdatum"] or "0000")[:4])
            if b["datum_art"] != "zahlung":
                if jahr_rechnung in (jahr, jahr - 1, jahr + 1):
                    offen.append(S.Hinweis(f"Beleg {b['text']}: Zahltag fehlt (zählt erst mit Zahltag)",
                                           f"/buecher/beleg/{b['quelle_id']}"))
                continue
            if _jahr_der_buchung(b) != jahr:
                continue
            kat = (b["kategorie"] or "").strip()
            posten = zuordnung.get(kat.lower())
            if posten is None:
                offen.append(S.Hinweis(f"Kategorie „{kat or '(ohne)'}“: welcher Werbungskosten-Art zuordnen?",
                                       "/erklaerungen/kategorien"))
                continue
            if posten == "keine":
                continue
            # gross: the 2025 Anlage V asks for the expense lines and then for the input tax "darin enthalten"
            brutto = -b["brutto_cent"]
            p[posten].wert_cent += brutto
            p[posten].belege.append({"typ": "buchung", "ref": b["id"], "text": b["text"], "cent": brutto})
            if b["ust_cent"]:
                p["vorsteuer_gezahlt"].wert_cent += -b["ust_cent"]
                p["vorsteuer_gezahlt"].belege.append({"typ": "buchung", "ref": b["id"], "text": b["text"],
                                                      "cent": -b["ust_cent"]})
    for key, text in ANGABEN.items():
        a = angabe(con, rt, objekt_id if key == "afa" else None, jahr, key)
        if a is None:
            p[key] = Posten(key, text, None)
            offen.append(S.Hinweis(f"{text} {jahr}: deine Angabe fehlt", f"/erklaerungen/angaben?jahr={jahr}"))
        else:
            p[key] = Posten(key, text, a["wert_cent"], erlaeuterung=f"deine Angabe vom {a['created_at'][:10]}: "
                                                                    f"{a['begruendung']}")
    return Jahreswerte(rt, objekt_id, jahr, p, offen)


# ── the split to partners ──────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class Anteil:
    halter_id: int
    halter: str
    quote: Decimal


def verteilung(con, rt: int, jahr: int) -> tuple[list[Anteil], list[S.Hinweis]]:
    """Partners of an entity with their quote, if the holdings are the same all year and add up to 100 %."""
    von, bis = date(jahr, 1, 1).isoformat(), date(jahr, 12, 31).isoformat()
    rows = [dict(r) for r in con.execute(
        "SELECT b.*, r.kuerzel AS halter FROM beteiligung b JOIN rechtstraeger r ON r.id=b.halter_id WHERE "
        "b.ziel_rt_id=? AND (b.gueltig_von IS NULL OR b.gueltig_von <= ?) AND (b.gueltig_bis IS NULL OR "
        "b.gueltig_bis >= ?)", (rt, bis, von))]
    fragen = []
    if not rows:
        fragen.append(S.Hinweis(f"Keine Beteiligten für {jahr} erfasst", "/anteile"))
        return [], fragen
    for r in rows:
        if (r["gueltig_von"] or "") > von or (r["gueltig_bis"] and r["gueltig_bis"] < bis):
            fragen.append(S.Hinweis(f"Beteiligung von {r['halter']} ändert sich im Jahr {jahr}: Verteilung bitte "
                                    "selbst festlegen", "/anteile"))
        if r["quote"] is None:
            fragen.append(S.Hinweis(f"Quote von {r['halter']} unklar", "/anteile"))
    if fragen:
        return [], fragen
    out = [Anteil(r["halter_id"], r["halter"], Decimal(r["quote"])) for r in rows]
    if sum(a.quote for a in out) != 100:
        return [], [S.Hinweis(f"Quoten ergeben {sum(a.quote for a in out)} % statt 100 %", "/anteile")]
    return sorted(out, key=lambda a: a.halter), []


def verteilen(cent: int, anteile: list[Anteil]) -> list[tuple[Anteil, int]]:
    """Split an amount by quotes in whole cents; rounding differences go to the largest share, then by name."""
    roh = [(a, B.runden(Decimal(cent) * a.quote / 100)) for a in anteile]
    diff = cent - sum(v for _, v in roh)
    if diff and roh:
        i = max(range(len(roh)), key=lambda j: (roh[j][0].quote, -j))
        a, v = roh[i]
        roh[i] = (a, v + diff)
    return roh


# ── worksheets ─────────────────────────────────────────────────────────────────────────────────────────────────────

KATALOG = paths.PKG_DIR / "config" / "erklaerungen.yaml"


@lru_cache(maxsize=1)
def _katalog_datei() -> dict:
    return yaml.safe_load(KATALOG.read_text(encoding="utf-8")) or {}


def formular(form: str) -> dict:
    return (_katalog_datei().get("formulare") or {})[form]


def katalog(form: str, jahr: int) -> Optional[dict]:
    return (formular(form).get("jahre") or {}).get(jahr)


@dataclass
class Zeile:
    zeile: Optional[str]
    kz: Optional[str]
    text: str
    wert_cent: Optional[int]
    belege: list[dict] = field(default_factory=list)
    erlaeuterung: str = ""


@dataclass
class Blatt:
    form: str
    titel: str
    rechtstraeger: dict
    objekt: Optional[dict]
    jahr: int
    katalog: Optional[dict]
    zeilen: list[Zeile]
    offen: list[S.Hinweis]
    verteilung: list[tuple[Anteil, int]] = field(default_factory=list)

    @property
    def fertig(self) -> bool:
        return self.katalog is not None and not self.offen

    def hash(self) -> str:
        data = [(z.zeile, z.kz, z.text, z.wert_cent, sorted(str(b["ref"]) for b in z.belege)) for z in self.zeilen]
        data.append([(a.halter_id, str(a.quote), v) for a, v in self.verteilung])
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()


EINNAHMEN = ("miete_wohnung", "miete_andere", "umlagen", "ust_vereinnahmt", "ust_vom_fa")
AUSGABEN = ("afa", "schuldzinsen", "erhaltung", "umgelegt", "nicht_umgelegt", "ust_an_fa", "sonstige_wk")


def _rt(con, rt: int) -> dict:
    r = con.execute("SELECT * FROM rechtstraeger WHERE id=?", (rt,)).fetchone()
    if r is None:
        raise S.Invalid({"rechtstraeger_id": "unbekannt"})
    return dict(r)


def objekte_des_jahres(con, rt: int, jahr: int) -> list[int]:
    """Properties with bookings of the entity in the year (by payment day, or rent month), in a stable order."""
    B.ableiten(con)
    ids = {b["objekt_id"] for b in B.liste(con, rechtstraeger_id=rt) if b["objekt_id"] and _jahr_der_buchung(b) == jahr}
    return sorted(ids)


def anlage_v(con, rt: int, objekt_id: int, jahr: int) -> Blatt:
    """Anlage V (person) or Anlage FE-V-Objekt (partnership) for one property and year."""
    r = _rt(con, rt)
    form = "anlage_v" if r["art"] == "person" else "fe_v_objekt"
    kat = katalog(form, jahr)
    obj = con.execute("SELECT * FROM objekt WHERE id=?", (objekt_id,)).fetchone()
    j = jahreswerte(con, rt, objekt_id, jahr)
    offen = list(j.offen)
    if kat is None:
        offen.insert(0, S.Hinweis(f"Für {formular(form)['titel']} {jahr} liegt kein Zeilenkatalog mit Quelle vor "
                                  "(config/erklaerungen.yaml).", "/erklaerungen"))
    n_objekte = len(objekte_des_jahres(con, rt, jahr))
    if n_objekte > 1:
        for key in ("ust_an_fa", "ust_vom_fa"):
            p = j.posten[key]
            if p.wert_cent:
                offen.append(S.Hinweis(f"{p.text}: {r['kuerzel']} hat {n_objekte} Objekte; Aufteilung auf die Objekte "
                                       "bitte selbst festlegen", "/erklaerungen/angaben"))
    einnahmen = sum(j.posten[k].wert_cent or 0 for k in EINNAHMEN)
    ausgaben = sum(j.posten[k].wert_cent or 0 for k in AUSGABEN)
    zeilen = []
    for f in (kat or {}).get("felder", []):
        w = f["wert"]
        if w.startswith("posten:"):
            p = j.posten[w.split(":", 1)[1]]
            zeilen.append(Zeile(f["zeile"], f["kz"], f["text"], p.wert_cent, p.belege, p.erlaeuterung))
        elif w == "summe_einnahmen":
            zeilen.append(Zeile(f["zeile"], f["kz"], f["text"], einnahmen))
        elif w == "summe_wk":
            zeilen.append(Zeile(f["zeile"], f["kz"], f["text"], ausgaben))
        elif w == "ueberschuss":
            zeilen.append(Zeile(f["zeile"], f["kz"], f["text"], einnahmen - ausgaben))
        else:
            raise ValueError(f"unbekannter Wert {w!r} im Katalog")
    verteilt: list[tuple[Anteil, int]] = []
    if form == "fe_v_objekt" and kat is not None:
        anteile, fragen = verteilung(con, rt, jahr)
        offen += fragen
        if anteile:
            verteilt = verteilen(einnahmen - ausgaben, anteile)
    return Blatt(form, formular(form)["titel"], r, dict(obj) if obj else None, jahr, kat, zeilen, offen, verteilt)


def ust_jahr(con, skid: int, jahr: int) -> Blatt:
    """Annual VAT return: the year's items as in the pre-returns, against the pre-returns the owner marked as filed."""
    from . import ustva as U
    sk = U._steuerkonto(con, skid)
    r = _rt(con, sk["rechtstraeger_id"])
    kat = katalog("ust_jahr", jahr)
    offen: list[S.Hinweis] = []
    if kat is None:
        offen.append(S.Hinweis(f"Für die USt-Jahreserklärung {jahr} liegt kein Zeilenkatalog mit Quelle vor.",
                               "/erklaerungen"))
    einnahmen, vorsteuer = U.posten(con, sk, [f"{jahr}-{m:02d}" for m in range(1, 13)], offen)

    def bmg(schluessel):
        ps = [p for p in einnahmen if p.hinweis.split("|")[0] == schluessel]
        return sum(p.netto_cent for p in ps), ps

    b19, p19 = bmg("ust19")
    b7, p7 = bmg("ust7")
    bfrei, pfrei = bmg("frei_4_12")
    steuer = B.runden(Decimal(b19) * Decimal("0.19")) + B.runden(Decimal(b7) * Decimal("0.07"))
    vst = sum(p.vst_cent for p in vorsteuer)
    verbleibend = steuer - vst
    soll = 0
    fehlend = []
    for z in U.zeitraeume(sk, date(jahr, 12, 31), 12 if sk["ust_zeitraum"] == "monat" else 4):
        fall = U.aktueller_fall(con, skid, z)
        if fall is None or fall["status"] != "uebermittelt":
            fehlend.append(z)
            continue
        w = {x["kennzahl"]: x["wert_cent"] for x in U.gespeicherte_werte(con, fall["id"])}
        soll += (w.get("83") or 0) + (w.get("39") or 0)
    if fehlend:
        offen.append(S.Hinweis(f"Voranmeldungen {', '.join(fehlend)} nicht als übermittelt markiert: das "
                               "Vorauszahlungssoll ist unvollständig", "/ustva"))
    werte = {"bmg_ust19": (b19, p19), "bmg_ust7": (b7, p7), "bmg_frei": (bfrei, pfrei), "steuer": (steuer, []),
             "vorsteuer": (vst, vorsteuer), "verbleibend": (verbleibend, []), "soll": (soll, []),
             "abschluss": (verbleibend - soll, [])}
    zeilen = []
    for f in (kat or {}).get("felder", []):
        wert, posten = werte[f["wert"].split(":", 1)[1]]
        belege = [{"typ": p.typ, "ref": p.ref, "text": p.text, "cent": p.netto_cent or p.vst_cent} for p in posten]
        erl = {"soll": "Summe der übermittelten Voranmeldungen (Kz 83) zuzüglich Sondervorauszahlung (Kz 39)",
               "steuer": "aus den Bemessungsgrundlagen gerechnet"}.get(f["wert"].split(":", 1)[1], "")
        zeilen.append(Zeile(f["zeile"], f["kz"], f["text"], wert, belege, erl))
    return Blatt("ust_jahr", formular("ust_jahr")["titel"], r, None, jahr, kat, zeilen, offen)


# ── confirming ─────────────────────────────────────────────────────────────────────────────────────────────────────

def aktuelles(con, form: str, rt: int, objekt_id: Optional[int], jahr: int) -> Optional[dict]:
    r = con.execute("SELECT * FROM arbeitsblatt WHERE art=? AND rechtstraeger_id=? AND objekt_id IS ? AND jahr=? AND "
                    "status<>'ersetzt' ORDER BY fassung DESC LIMIT 1", (form, rt, objekt_id, jahr)).fetchone()
    return dict(r) if r else None


def bestaetigen(con, blatt: Blatt, actor: str = audit.OWNER) -> int:
    if not blatt.fertig:
        raise S.Invalid({"blatt": "noch offene Punkte: " + "; ".join(h.text for h in blatt.offen)})
    oid = blatt.objekt["id"] if blatt.objekt else None
    with DB.tx(con):
        alt = aktuelles(con, blatt.form, blatt.rechtstraeger["id"], oid, blatt.jahr)
        if alt and alt["werte_hash"] == blatt.hash():
            raise S.Invalid({"blatt": "diese Werte sind schon bestätigt"})
        if alt and alt["status"] == "bestaetigt":
            con.execute("UPDATE arbeitsblatt SET status='ersetzt' WHERE id=?", (alt["id"],))
        inhalt = {"zeilen": [z.__dict__ for z in blatt.zeilen],
                  "verteilung": [{"halter_id": a.halter_id, "halter": a.halter, "quote": str(a.quote), "cent": v}
                                 for a, v in blatt.verteilung]}
        aid = con.execute("INSERT INTO arbeitsblatt(art, rechtstraeger_id, objekt_id, jahr, fassung, status, katalog, "
                          "werte_hash, inhalt_json, bestaetigt_am, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (blatt.form, blatt.rechtstraeger["id"], oid, blatt.jahr, (alt["fassung"] + 1) if alt else 1,
                           "bestaetigt", blatt.katalog["quelle"], blatt.hash(),
                           json.dumps(inhalt, ensure_ascii=False, default=str), DB.now_utc(), DB.now_utc())).lastrowid
        audit.log(con, "arbeitsblatt_bestaetigt", actor=actor, tbl="arbeitsblatt", row_id=aid,
                  note=f"{blatt.titel} {blatt.rechtstraeger['kuerzel']} {blatt.jahr}")
    return aid


def als_uebermittelt(con, aid: int, am: str, actor: str = audit.OWNER) -> None:
    try:
        tag = date.fromisoformat(am)
    except ValueError:
        raise S.Invalid({"am": "Datum als JJJJ-MM-TT"})
    if tag > date.today():
        raise S.Invalid({"am": "liegt in der Zukunft"})
    with DB.tx(con):
        n = con.execute("UPDATE arbeitsblatt SET status='uebermittelt', uebermittelt_am=? WHERE id=? AND "
                        "status='bestaetigt'", (tag.isoformat(), aid)).rowcount
        if not n:
            raise S.Invalid({"am": "nur ein bestätigtes, noch nicht übermitteltes Blatt"})
        audit.log(con, "arbeitsblatt_uebermittelt", actor=actor, tbl="arbeitsblatt", row_id=aid, note=tag.isoformat())


# ── a person's income overview ─────────────────────────────────────────────────────────────────────────────────────

TEXT_ANGABEN = {"einkunftsart_handel": "Einkunftsart der Einnahmen und Ausgaben aus mail-to-ledger"}


def angabe_text_setzen(con, rt: int, jahr: int, schluessel: str, text: str, begruendung: str,
                       actor: str = audit.OWNER) -> None:
    errors = {}
    if schluessel not in TEXT_ANGABEN:
        errors["schluessel"] = "unbekannt"
    if not (text or "").strip():
        errors["text"] = "fehlt"
    if not (begruendung or "").strip():
        errors["begruendung"] = "bitte begründen (z. B. Rücksprache mit …, Fundstelle)"
    if errors:
        raise S.Invalid(errors)
    with DB.tx(con):
        con.execute("INSERT INTO steuer_angabe(rechtstraeger_id, objekt_id, jahr, schluessel, text, begruendung, "
                    "created_at) VALUES (?,?,?,?,?,?,?)", (rt, None, jahr, schluessel, text.strip(),
                                                           begruendung.strip(), DB.now_utc()))
        audit.log(con, "steuer_angabe", actor=actor, tbl="rechtstraeger", row_id=rt,
                  after={"jahr": jahr, "schluessel": schluessel, "text": text.strip()})


@dataclass
class Einkunft:
    art: str                    # "eigen", "anteil", "handel"
    text: str
    cent: Optional[int]
    quelle: str                 # how it was derived
    link: str = ""


def person_uebersicht(con, rt: int, jahr: int) -> tuple[list[Einkunft], list[S.Hinweis]]:
    """What a person's annual return draws on, as far as the cockpit knows it: own letting (Anlage V per property),
    shares in letting partnerships (from their CONFIRMED worksheets) and the trading books from mail-to-ledger.
    Indirect holdings through a company are not income of the person and are not listed."""
    from . import mailledger
    r = _rt(con, rt)
    out: list[Einkunft] = []
    offen: list[S.Hinweis] = []
    for oid in objekte_des_jahres(con, rt, jahr):
        b = anlage_v(con, rt, oid, jahr)
        fall = aktuelles(con, b.form, rt, oid, jahr)
        ueb = next((z.wert_cent for z in b.zeilen if z.text == "Überschuss"), None)
        link = f"/erklaerungen/v/{rt}/{oid}/{jahr}"
        if fall is None:
            offen.append(S.Hinweis(f"{b.titel} {b.objekt['kuerzel'] if b.objekt else ''}: noch nicht bestätigt", link))
        out.append(Einkunft("eigen", f"Vermietung {b.objekt['kuerzel'] if b.objekt else '?'} (eigene Anlage V)", ueb,
                            "bestätigtes Arbeitsblatt" if fall else "Entwurf", link))
    von, bis = f"{jahr}-01-01", f"{jahr}-12-31"
    for g in con.execute("SELECT DISTINCT b.ziel_rt_id, r.kuerzel, r.art FROM beteiligung b JOIN rechtstraeger r ON "
                         "r.id=b.ziel_rt_id WHERE b.halter_id=? AND (b.gueltig_von IS NULL OR b.gueltig_von <= ?) AND "
                         "(b.gueltig_bis IS NULL OR b.gueltig_bis >= ?)", (rt, bis, von)):
        if g["art"] not in ("gbr", "gemeinschaft"):
            continue
        for oid in objekte_des_jahres(con, g["ziel_rt_id"], jahr):
            link = f"/erklaerungen/v/{g['ziel_rt_id']}/{oid}/{jahr}"
            fall = aktuelles(con, "fe_v_objekt", g["ziel_rt_id"], oid, jahr)
            okz = con.execute("SELECT kuerzel FROM objekt WHERE id=?", (oid,)).fetchone()[0]
            if fall is None:
                offen.append(S.Hinweis(f"Feststellung {g['kuerzel']} {okz}: noch nicht bestätigt, Anteil fehlt", link))
                out.append(Einkunft("anteil", f"Anteil an {g['kuerzel']} ({okz})", None, "fehlt", link))
                continue
            vt = json.loads(fall["inhalt_json"])["verteilung"]
            mein = next((v["cent"] for v in vt if v.get("halter_id") == rt), None)
            out.append(Einkunft("anteil", f"Anteil an {g['kuerzel']} ({okz})", mein,
                                f"bestätigte Feststellung, Fassung {fall['fassung']}", link))
    ml = mailledger.summen(con, rt, jahr)
    if ml is not None:
        art = angabe(con, rt, None, jahr, "einkunftsart_handel")
        if art is None:
            offen.append(S.Hinweis("Einkunftsart der Zahlen aus mail-to-ledger: deine Angabe fehlt",
                                   f"/erklaerungen/person/{rt}/{jahr}#handel"))
        out.append(Einkunft("handel", f"Handel laut mail-to-ledger ({art['text'] if art else 'Einkunftsart offen'})",
                            ml["netto"], f"Import vom {ml['import']['created_at'][:10]}, {ml['import']['zeilen']} Zeilen",
                            f"/erklaerungen/person/{rt}/{jahr}#handel"))
    if r["art"] != "person":
        offen.insert(0, S.Hinweis("Die Übersicht gilt für natürliche Personen.", "/erklaerungen"))
    return out, offen
