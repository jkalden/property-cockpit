"""Books (milestone 9): income and expenses of the partnerships and persons who let property, on the cash basis.

Where bookings come from (only from what the owner has already confirmed):
- a confirmed assignment of a bank line to a lease and month: income on the bank day ("zahlung");
- a "received" / "partly received" answer for a lease without bank import: income for that rent month, payment day
  unknown ("mietmonat");
- an accepted receipt: expense (or credit) on the day it was paid ("zahlung"), once the owner has set it or picked
  the bank line; until then on the invoice date ("rechnung"). Input tax always goes by `rechnungsdatum`.

VAT per booking:
- rent: from the lease terms valid in the rent month. "ja" = 19 % contained in the amount, "nein" = tax-exempt
  letting, "unklar" = unclear, and the VAT draft for that period stops until it is answered;
- receipts: the VAT amounts on the receipt are input tax. Whether it is deductible is decided by rules only where
  nothing needs weighing: the owner's entity has no VAT registration -> none; every unit of the property is let with
  VAT -> full; every unit without -> none. Everything else (mixed property, no property, missing answers) is a
  question to the owner, who enters a percentage with a reason. Nothing is split automatically.

Signs: amounts are seen from the entity's cash: income positive, expense negative (gross, net and VAT alike).
`vst_abziehbar_cent` is the deductible input tax as it goes into the return: positive for an invoice, negative for a
credit note.

A booking is never edited. When its source changes (an assignment is reversed, a lease term or an answer changes),
`ableiten` reverses it with the reason and writes a new one that points back to it.
"""
from __future__ import annotations

import json
from dataclasses import astuple, dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from . import audit
from . import db as DB
from . import mieten as M
from . import stammdaten as S
from . import vertraege as V

SATZ = {19: Decimal("0.19"), 7: Decimal("0.07")}
STEUER_TEXT = {"ust19": "19 % USt", "ust7": "7 % USt", "frei_4_12": "steuerfreie Vermietung", "vst": "mit Vorsteuer",
               "ohne": "ohne USt", "unklar": "USt unklar"}
VST_TEXT = {"voll": "voll abziehbar", "keine": "nicht abziehbar", "frage": "Abzug offen (Frage)",
            "anteil": "anteilig (deine Angabe)"}


def runden(d: Decimal) -> int:
    return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def aufteilen(brutto: int, satz: int) -> tuple[int, int]:
    """Gross amount with VAT contained -> (net, VAT), cents; VAT = gross - rounded net."""
    netto = runden(Decimal(brutto) / (1 + SATZ[satz]))
    return netto, brutto - netto


@dataclass(frozen=True)
class Soll:
    """A booking as it should exist now (compared field by field with the stored one)."""
    schluessel: str
    rechtstraeger_id: Optional[int]
    objekt_id: Optional[int]
    art: str
    datum: Optional[str]
    datum_art: str
    brutto_cent: int
    netto_cent: Optional[int]
    ust_cent: int
    ust_satz: Optional[int]
    steuer: str
    vst_abziehbar_cent: Optional[int]
    vst_regel: Optional[str]
    kategorie: Optional[str]
    text: Optional[str]
    quelle: str
    quelle_id: Optional[int]
    mietmonat: Optional[str]
    vertrag_id: Optional[int]
    rechnungsdatum: Optional[str] = None      # receipts: the invoice day (input tax); `datum` is the payment day


FELDER = tuple(Soll.__dataclass_fields__)


def _objekt_von_vertrag(con, vid: int) -> Optional[int]:
    rows = {r[0] for r in con.execute("SELECT e.objekt_id FROM vertrag_einheit ve JOIN einheit e ON e.id=ve.einheit_id "
                                      "WHERE ve.vertrag_id=?", (vid,))}
    return rows.pop() if len(rows) == 1 else None


def _miete(con, key: str, vid: int, monat: str, brutto: int, datum: Optional[str], datum_art: str, qid: int,
           quelle: str, text: str) -> Soll:
    v = V.get(con, vid)
    b = V.bedingung_am(con, vid, f"{monat}-01")
    ust = b["ust"] if b else "unklar"
    if ust == "ja":
        netto, steuer_cent = aufteilen(brutto, 19)
        steuer, satz = "ust19", 19
    elif ust == "nein":
        netto, steuer_cent, steuer, satz = brutto, 0, "frei_4_12", None
    else:
        netto, steuer_cent, steuer, satz = None, 0, "unklar", None
    return Soll(key, v["vermieter_id"], _objekt_von_vertrag(con, vid), "einnahme", datum, datum_art, brutto, netto,
                steuer_cent, satz, steuer, None, None, "Miete", f"{v['kuerzel']} {monat}: {text}", quelle, qid, monat,
                vid)


def _vst_regel(con, beleg: dict, vst: int) -> tuple[str, Optional[int], str]:
    """(rule, deductible cents, why) for a receipt's input tax."""
    a = con.execute("SELECT prozent, begruendung FROM vorsteuer_anteil WHERE beleg_id=? ORDER BY id DESC LIMIT 1",
                    (beleg["id"],)).fetchone()
    if a is not None:
        return "anteil", runden(Decimal(vst) * Decimal(a["prozent"]) / 100), f"{a['prozent']} %: {a['begruendung']}"
    rt = beleg["rechtstraeger_id"]
    if rt is None:
        return "frage", None, "Rechtsträger fehlt"
    zeitraeume = {r[0] for r in con.execute("SELECT ust_zeitraum FROM steuerkonto WHERE rechtstraeger_id=? AND "
                                            "archiviert_am IS NULL", (rt,))}
    if zeitraeume and zeitraeume <= {"keiner"}:
        return "keine", 0, "der Rechtsträger gibt keine Umsatzsteuer-Anmeldungen ab"
    if not zeitraeume & {"monat", "quartal", "jahr"}:
        return "frage", None, "Umsatzsteuer-Zeitraum des Rechtsträgers unklar"
    if beleg["objekt_id"] is None:
        return "frage", None, "kein Objekt am Beleg"
    tag = beleg["datum"] or ""
    einheiten = [r[0] for r in con.execute("SELECT id FROM einheit WHERE objekt_id=? AND archiviert_am IS NULL",
                                           (beleg["objekt_id"],))]
    optionen = {S.ust_am(con, e, tag) for e in einheiten} if tag else {"unklar"}
    if not einheiten:
        return "frage", None, "das Objekt hat keine Einheiten"
    if optionen == {"ja"}:
        return "voll", vst, "alle Einheiten des Objekts mit Umsatzsteuer vermietet"
    if optionen == {"nein"}:
        return "keine", 0, "alle Einheiten des Objekts ohne Umsatzsteuer vermietet"
    return "frage", None, "Objekt gemischt oder USt-Option unklar: Anteil bitte selbst festlegen"


def _beleg(con, b: dict) -> Soll:
    ust = json.loads(b["ust_json"] or "[]")
    vst = sum(u["betrag_cent"] for u in ust)
    saetze = {u["satz"] for u in ust}
    brutto = b["brutto_cent"] or 0
    text = b["aussteller"] or "Beleg"
    if b["rechtstraeger_id"] is None:
        steuer, regel, abz, warum = "unklar", None, None, "Rechtsträger fehlt"
    elif not ust:
        steuer, regel, abz, warum = "ohne", None, None, ""
    else:
        steuer = "vst"
        regel, abz, warum = _vst_regel(con, b, vst)
    bezahlt = b.get("bezahlt_am")
    return Soll(f"beleg:{b['id']}", b["rechtstraeger_id"], b["objekt_id"], "ausgabe" if brutto >= 0 else "einnahme",
                bezahlt or b["datum"], "zahlung" if bezahlt else "rechnung", -brutto, -(brutto - vst), -vst,
                saetze.pop() if len(saetze) == 1 else None, steuer, abz, regel, b["kategorie"],
                f"{text}" + (f" · {warum}" if warum else ""), "beleg", b["id"], None, None, b["datum"])


def soll_buchungen(con) -> tuple[list[Soll], list[S.Hinweis]]:
    out: list[Soll] = []
    fragen: list[S.Hinweis] = []
    for z in con.execute("SELECT z.*, u.buchungstag FROM zuordnung z JOIN umsatz u ON u.id=z.umsatz_id "
                         "WHERE z.storniert_am IS NULL AND z.bestaetigt_am IS NOT NULL ORDER BY z.id"):
        out.append(_miete(con, f"miete:{z['id']}", z["vertrag_id"], z["monat"], z["betrag_cent"], z["buchungstag"],
                          "zahlung", z["id"], "miete", "Zahlung laut Konto"))
    for a in con.execute("SELECT * FROM soll_bestaetigung WHERE status IN ('eingegangen','teilweise') "
                         "ORDER BY vertrag_id, monat"):
        betrag = a["betrag_cent"] if a["status"] == "teilweise" else M.soll(con, a["vertrag_id"], a["monat"]).betrag_cent
        v = V.get(con, a["vertrag_id"])
        if betrag is None:
            fragen.append(S.Hinweis(f"{v['kuerzel']} {a['monat']}: als eingegangen bestätigt, aber die Höhe ist "
                                    "unklar (Vertragsbedingungen)", f"/vertraege/{a['vertrag_id']}"))
            continue
        out.append(_miete(con, f"abfrage:{a['vertrag_id']}:{a['monat']}", a["vertrag_id"], a["monat"], betrag, None,
                          "mietmonat", None, "miete_abfrage", "laut deiner Angabe eingegangen"))
    for b in con.execute("SELECT * FROM beleg WHERE storniert_am IS NULL ORDER BY id"):
        out.append(_beleg(con, dict(b)))
    return out, fragen


def ableiten(con, actor: str = audit.SYSTEM) -> dict:
    """Bring the stored bookings in line with their sources. Returns counts. The app calls this when it starts and
    after every request that is not a GET (app.py); what reads the books does not write them."""
    soll, _ = soll_buchungen(con)
    neu = storniert = 0
    with DB.tx(con):
        aktiv = {r["schluessel"]: r for r in con.execute("SELECT * FROM buchung WHERE storniert_am IS NULL")}
        gewollt = {s.schluessel: s for s in soll}
        for key, r in aktiv.items():
            if key not in gewollt:
                con.execute("UPDATE buchung SET storniert_am=?, storno_grund=? WHERE id=?",
                            (DB.now_utc(), "Quelle storniert oder zurückgenommen", r["id"]))
                storniert += 1
        for key, s in gewollt.items():
            alt = aktiv.get(key)
            if alt is not None and tuple(alt[f] for f in FELDER) == astuple(s):
                continue
            if alt is not None:
                con.execute("UPDATE buchung SET storniert_am=?, storno_grund=? WHERE id=?",
                            (DB.now_utc(), "Quelle geändert", alt["id"]))
                storniert += 1
            bid = con.execute(f"INSERT INTO buchung({', '.join(FELDER)}, created_at) VALUES "
                              f"({', '.join('?' * len(FELDER))}, ?)", (*astuple(s), DB.now_utc())).lastrowid
            if alt is not None:
                con.execute("UPDATE buchung SET ersetzt_durch=? WHERE id=?", (bid, alt["id"]))
            neu += 1
        if neu or storniert:
            audit.log(con, "buchungen", actor=actor, note=f"{neu} neu, {storniert} storniert")
    return {"neu": neu, "storniert": storniert}


def vorsteuer_anteil(con, beleg_id: int, prozent: str, begruendung: str, actor: str = audit.OWNER) -> None:
    """The owner's decision for a receipt's deductible input tax, in percent, with the reason."""
    errors = {}
    try:
        p = S.parse_decimal(prozent)
        if not (0 <= p <= 100) or p != p.quantize(Decimal("0.01")):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        errors["prozent"] = "0 bis 100, höchstens zwei Nachkommastellen"
    if not (begruendung or "").strip():
        errors["begruendung"] = "bitte begründen (z. B. Flächenschlüssel laut …)"
    if con.execute("SELECT 1 FROM beleg WHERE id=? AND storniert_am IS NULL", (beleg_id,)).fetchone() is None:
        errors["beleg"] = "unbekannt"
    if errors:
        raise S.Invalid(errors)
    with DB.tx(con):
        con.execute("INSERT INTO vorsteuer_anteil(beleg_id, prozent, begruendung, created_at) VALUES (?,?,?,?)",
                    (beleg_id, format(p.normalize(), "f"), begruendung.strip(), DB.now_utc()))
        audit.log(con, "vorsteuer_anteil", actor=actor, tbl="beleg", row_id=beleg_id,
                  after={"prozent": format(p.normalize(), "f"), "begruendung": begruendung.strip()})
        ableiten(con, actor=actor)


def zahlung_kandidaten(con, beleg_id: int) -> list[dict]:
    """Bank lines that could be this receipt's payment: same amount, an account of the receipt's entity, from 30 days
    before to 120 days after the invoice, not rent and not taken by another receipt. Only shown; the owner picks."""
    b = con.execute("SELECT * FROM beleg WHERE id=?", (beleg_id,)).fetchone()
    if b is None or b["brutto_cent"] is None or b["rechtstraeger_id"] is None or not b["datum"]:
        return []
    from datetime import date, timedelta
    tag = date.fromisoformat(b["datum"])
    return [dict(r) for r in con.execute(
        "SELECT u.*, k.bezeichnung AS konto FROM umsatz u JOIN konto k ON k.id=u.konto_id WHERE k.inhaber_id=? AND "
        "u.betrag_cent=? AND u.buchungstag BETWEEN ? AND ? AND NOT EXISTS (SELECT 1 FROM zuordnung z WHERE "
        "z.umsatz_id=u.id AND z.storniert_am IS NULL) AND NOT EXISTS (SELECT 1 FROM beleg x WHERE "
        "x.bezahlt_umsatz_id=u.id AND x.id<>? AND x.storniert_am IS NULL) ORDER BY u.buchungstag",
        (b["rechtstraeger_id"], -b["brutto_cent"], (tag - timedelta(days=30)).isoformat(),
         (tag + timedelta(days=120)).isoformat(), beleg_id))]


def zahlung_setzen(con, beleg_id: int, am: str = "", umsatz_id: Optional[int] = None,
                   actor: str = audit.OWNER) -> None:
    """Record when a receipt was paid: a bank line the owner picked (its booking day) or a day he types."""
    b = con.execute("SELECT * FROM beleg WHERE id=? AND storniert_am IS NULL", (beleg_id,)).fetchone()
    if b is None:
        raise S.Invalid({"beleg": "unbekannt"})
    if umsatz_id:
        if umsatz_id not in {k["id"] for k in zahlung_kandidaten(con, beleg_id)}:
            raise S.Invalid({"umsatz_id": "dieser Umsatz passt nicht zum Beleg"})
        tag = con.execute("SELECT buchungstag FROM umsatz WHERE id=?", (umsatz_id,)).fetchone()[0]
    else:
        tag = V._date(am, "bezahlt_am")
        if tag is None:
            raise S.Invalid({"bezahlt_am": "Datum nötig"})
    with DB.tx(con):
        con.execute("UPDATE beleg SET bezahlt_am=?, bezahlt_umsatz_id=? WHERE id=?", (tag, umsatz_id or None, beleg_id))
        if umsatz_id:
            con.execute("UPDATE umsatz SET ignoriert_grund=? WHERE id=? AND ignoriert_grund IS NULL",
                        (f"Zahlung zu Beleg {beleg_id}", umsatz_id))
        audit.log(con, "beleg_bezahlt", actor=actor, tbl="beleg", row_id=beleg_id,
                  before={"bezahlt_am": b["bezahlt_am"]}, after={"bezahlt_am": tag, "umsatz_id": umsatz_id})
        ableiten(con, actor=actor)


def beleg_stornieren(con, beleg_id: int, grund: str, actor: str = audit.OWNER) -> None:
    """Void an accepted receipt. Its booking is reversed, its bank line is free again, and its card goes back to the
    inbox so the document can be accepted anew or discarded."""
    if not grund.strip():
        raise S.Invalid({"grund": "bitte einen Grund angeben"})
    with DB.tx(con):
        b = con.execute("SELECT * FROM beleg WHERE id=? AND storniert_am IS NULL", (beleg_id,)).fetchone()
        if b is None:
            raise S.Invalid({"grund": "schon storniert oder unbekannt"})
        now = DB.now_utc()
        con.execute("UPDATE beleg SET storniert_am=?, storno_grund=? WHERE id=?", (now, grund.strip(), beleg_id))
        con.execute("UPDATE umsatz SET ignoriert_grund=NULL WHERE ignoriert_grund=?", (f"Zahlung zu Beleg {beleg_id}",))
        con.execute("UPDATE eingang SET status='offen', ergebnis_tbl=NULL, ergebnis_id=NULL, entschieden_am=NULL "
                    "WHERE ergebnis_tbl='beleg' AND ergebnis_id=?", (beleg_id,))
        con.execute("UPDATE dokument SET status='vorschlag', updated_at=? WHERE id=?", (now, b["dokument_id"]))
        audit.log(con, "beleg_storno", actor=actor, tbl="beleg", row_id=beleg_id,
                  before={"bezahlt_umsatz_id": b["bezahlt_umsatz_id"]}, after={"grund": grund.strip()})
        ableiten(con, actor=actor)


def liste(con, rechtstraeger_id: Optional[int] = None, von: str = "", bis: str = "",
          storniert: bool = False) -> list[dict]:
    cond, args = [], []
    if not storniert:
        cond.append("b.storniert_am IS NULL")
    if rechtstraeger_id:
        cond.append("b.rechtstraeger_id=?")
        args.append(rechtstraeger_id)
    if von:
        cond.append("coalesce(b.datum, b.mietmonat || '-01') >= ?")
        args.append(von)
    if bis:
        cond.append("coalesce(b.datum, b.mietmonat || '-01') <= ?")
        args.append(bis)
    sql = ("SELECT b.*, r.kuerzel AS rt, o.kuerzel AS objekt FROM buchung b LEFT JOIN rechtstraeger r ON "
           "r.id=b.rechtstraeger_id LEFT JOIN objekt o ON o.id=b.objekt_id"
           + (" WHERE " + " AND ".join(cond) if cond else "")
           + " ORDER BY coalesce(b.datum, b.mietmonat || '-01') DESC, b.id DESC")
    return [dict(r) for r in con.execute(sql, args)]


def fragen(con) -> list[S.Hinweis]:
    """What the owner has to answer before the books (and the VAT drafts built on them) are complete."""
    _, out = soll_buchungen(con)
    for b in con.execute("SELECT * FROM buchung WHERE storniert_am IS NULL AND (vst_regel='frage' OR steuer='unklar') "
                         "ORDER BY id"):
        if b["quelle"] == "beleg":
            out.append(S.Hinweis(f"Beleg {b['text']}: {'Vorsteuer-Abzug festlegen' if b['vst_regel'] == 'frage' else 'Rechtsträger fehlt'}",
                                 f"/buecher/beleg/{b['quelle_id']}"))
        else:
            out.append(S.Hinweis(f"{b['text']}: Umsatzsteuer im Vertrag unklar", f"/vertraege/{b['vertrag_id']}"))
    for k in con.execute("SELECT s.id, r.kuerzel FROM steuerkonto s JOIN rechtstraeger r ON r.id=s.rechtstraeger_id "
                         "WHERE s.archiviert_am IS NULL AND s.versteuerung='unklar' AND s.ust_zeitraum IN "
                         "('monat','quartal')"):
        out.append(S.Hinweis(f"Steuerkonto {k['kuerzel']}: Soll- oder Ist-Versteuerung? (bestimmt den Monat jeder "
                             "Mieteinnahme in der Voranmeldung)", f"/e/steuerkonto/{k['id']}"))
    return out
