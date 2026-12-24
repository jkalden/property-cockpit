"""VAT pre-return drafts (Umsatzsteuer-Voranmeldung, milestone 9). The cockpit PREPARES; the owner confirms the draft,
types the figures into Mein ELSTER (or Lexware for the GmbH) and marks the return as filed. Nothing is sent.

Which figures, and where they come from, is in config/ustva.yaml: one catalog per year, each with its official
source. A year without a catalog gets no draft (the form is not guessed).

Per tax account and period:
- output tax: on the ACCRUAL basis ("soll") from the rent each lease owes for the months of the period, paid or not;
  on the CASH basis ("ist", only where the tax office allowed it) from the rent received in the period. Which basis
  applies is a field of the tax account; while it is "unklar" there is no draft;
- input tax: from receipts dated in the period, as far as deductible (see buecher.py);
- every figure lists the bookings or lease months it is made of.

A draft is a live computation. Confirming it stores the figures as a `steuerfall` with its derivation; if the data
change afterwards, the page says so. After "filed" a changed draft becomes a corrected return (fassung + 1).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal
from functools import lru_cache
from typing import Optional

import yaml

from . import audit, paths
from . import buecher as B
from . import db as DB
from . import mieten as M
from . import stammdaten as S
from . import vertraege as V

KATALOG = paths.PKG_DIR / "config" / "ustva.yaml"


class UstvaFehler(ValueError):
    pass


@lru_cache(maxsize=1)
def _katalog_datei() -> dict:
    return yaml.safe_load(KATALOG.read_text(encoding="utf-8")) or {}


def katalog(jahr: int) -> Optional[dict]:
    return (_katalog_datei().get("jahre") or {}).get(jahr)


def monate_von(zeitraum: str) -> list[str]:
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", zeitraum):
        return [zeitraum]
    m = re.fullmatch(r"(\d{4})-Q([1-4])", zeitraum)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        return [f"{y:04d}-{3 * (q - 1) + i:02d}" for i in (1, 2, 3)]
    raise UstvaFehler("Zeitraum als JJJJ-MM oder JJJJ-Qn")


def zeitraeume(sk: dict, bis: date, anzahl: int = 6) -> list[str]:
    if sk["ust_zeitraum"] == "monat":
        return M.monate(bis.strftime("%Y-%m"), anzahl)
    if sk["ust_zeitraum"] == "quartal":
        q = (bis.month - 1) // 3 + 1
        out, y = [], bis.year
        for _ in range(anzahl):
            out.append(f"{y}-Q{q}")
            q -= 1
            if q == 0:
                y, q = y - 1, 4
        return list(reversed(out))
    return []


@dataclass
class Posten:
    typ: str                    # "buchung" or "soll" (a lease month on the accrual basis)
    ref: str                    # buchung id, or "vertrag_id:YYYY-MM"
    text: str
    netto_cent: int = 0
    ust_cent: int = 0
    vst_cent: int = 0
    hinweis: str = ""


@dataclass
class Wert:
    kz: str
    text: str
    art: str
    wert_cent: Optional[int]
    posten: list[Posten] = field(default_factory=list)
    erlaeuterung: str = ""


@dataclass
class Entwurf:
    steuerkonto: dict
    zeitraum: str
    katalog: Optional[dict]
    werte: list[Wert]
    offen: list[S.Hinweis]
    basis: str

    @property
    def fertig(self) -> bool:
        return not self.offen and self.katalog is not None

    def hash(self) -> str:
        data = [(w.kz, w.wert_cent, sorted(p.ref for p in w.posten)) for w in self.werte]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def _runden(cent: int, regel: str) -> int:
    """Rounding as the catalog says, result in cents."""
    d = Decimal(cent) / 100
    if regel == "euro_abrunden":
        return int(d.to_integral_value(rounding=ROUND_DOWN)) * 100
    if regel == "cent":
        return cent
    raise UstvaFehler(f"unbekannte Rundungsregel {regel!r} im Katalog")


def _steuerkonto(con, skid: int) -> dict:
    r = con.execute("SELECT s.*, r.kuerzel AS rt, r.name AS rt_name FROM steuerkonto s JOIN rechtstraeger r ON "
                    "r.id=s.rechtstraeger_id WHERE s.id=?", (skid,)).fetchone()
    if r is None:
        raise UstvaFehler("Steuerkonto unbekannt")
    return dict(r)


def _einnahmen_soll(con, rt: int, monate: list[str], offen: list) -> list[Posten]:
    out = []
    for v in con.execute("SELECT * FROM vertrag WHERE vermieter_id=? AND archiviert_am IS NULL", (rt,)):
        v = dict(v)
        for m in monate:
            if not M._laeuft(v, m):
                continue
            s = M.soll(con, v["id"], m)
            b = V.bedingung_am(con, v["id"], f"{m}-01")
            if not s.klar or b is None:
                offen.append(S.Hinweis(f"{v['kuerzel']} {m}: Miete für die Voranmeldung unklar ({s.grund})",
                                       f"/vertraege/{v['id']}"))
                continue
            if b["ust"] == "ja":
                netto, ust = B.aufteilen(s.betrag_cent, 19)
                out.append(Posten("soll", f"{v['id']}:{m}", f"{v['kuerzel']} {m} (vereinbart)", netto, ust,
                                  hinweis="ust19"))
            else:
                out.append(Posten("soll", f"{v['id']}:{m}", f"{v['kuerzel']} {m} (vereinbart)", s.betrag_cent, 0,
                                  hinweis="frei_4_12"))
    return out


def _monat_der_buchung(b: dict) -> str:
    """Rent: the payment day (or the rent month); receipts: the invoice day, since input tax goes by invoice."""
    if b["quelle"] == "beleg":
        return (b["rechnungsdatum"] or b["datum"] or "")[:7]
    return (b["datum"] or f"{b['mietmonat']}-01")[:7]


def entwurf(con, skid: int, zeitraum: str) -> Entwurf:
    sk = _steuerkonto(con, skid)
    monate = monate_von(zeitraum)
    kat = katalog(int(zeitraum[:4]))
    offen: list[S.Hinweis] = []
    if kat is None:
        offen.append(S.Hinweis(f"Für {zeitraum[:4]} liegt kein Kennzahlen-Katalog mit Quelle vor "
                               "(config/ustva.yaml); kein Entwurf.", "/ustva"))
    if sk["ust_zeitraum"] not in ("monat", "quartal"):
        offen.append(S.Hinweis("Das Steuerkonto gibt laut Stammdaten keine monatliche oder vierteljährliche "
                               "Voranmeldung ab.", f"/e/steuerkonto/{skid}"))
    einnahmen, vorsteuer = posten(con, sk, monate, offen)
    svz = None
    if kat and any(f["art"] == "sondervorauszahlung" for f in kat["felder"]) and letzter_zeitraum(zeitraum):
        if sk["dauerfrist"] == "ja":
            svz = sondervorauszahlung(con, skid, int(zeitraum[:4]))
            if svz is None:
                offen.append(S.Hinweis(f"Sondervorauszahlung {zeitraum[:4]} eintragen (wird in der letzten "
                                       "Voranmeldung des Jahres abgezogen)", f"/ustva/{skid}/{zeitraum}#svz"))
        elif sk["dauerfrist"] == "unklar":
            offen.append(S.Hinweis("Dauerfristverlängerung am Steuerkonto unklar (bestimmt den Abzug der "
                                   "Sondervorauszahlung)", f"/e/steuerkonto/{skid}"))
    werte = _rechnen(kat, einnahmen, vorsteuer, svz) if kat else []
    return Entwurf(sk, zeitraum, kat, werte, offen, sk["versteuerung"])


def posten(con, sk: dict, monate: list[str], offen: list) -> tuple[list[Posten], list[Posten]]:
    """Output-tax items and deductible input-tax items of a tax account for the given months (shared by the
    pre-return and the annual return). Unclear points are appended to `offen`."""
    skid = sk["id"]
    buchungen = [b for b in B.liste(con, rechtstraeger_id=sk["rechtstraeger_id"])
                 if _monat_der_buchung(b) in monate]
    einnahmen: list[Posten] = []
    basis = sk["versteuerung"]
    if basis == "soll":
        einnahmen = _einnahmen_soll(con, sk["rechtstraeger_id"], monate, offen)
    elif basis == "ist":
        for b in buchungen:
            if b["quelle"] not in ("miete", "miete_abfrage"):
                continue
            if b["steuer"] == "unklar":
                offen.append(S.Hinweis(f"{b['text']}: Umsatzsteuer im Vertrag unklar", f"/vertraege/{b['vertrag_id']}"))
                continue
            einnahmen.append(Posten("buchung", str(b["id"]), b["text"], b["netto_cent"], b["ust_cent"],
                                    hinweis=b["steuer"] if b["datum_art"] == "zahlung" else
                                    b["steuer"] + "|Zahlungstag unbekannt, Mietmonat verwendet"))
    else:
        offen.append(S.Hinweis("Soll- oder Ist-Versteuerung ist am Steuerkonto nicht angegeben.",
                               f"/e/steuerkonto/{skid}"))
    vorsteuer: list[Posten] = []
    for b in buchungen:
        if b["quelle"] != "beleg" or b["steuer"] != "vst":
            continue
        if b["vst_regel"] == "frage":
            offen.append(S.Hinweis(f"Beleg {b['text']}: Vorsteuer-Abzug festlegen", f"/buecher/beleg/{b['quelle_id']}"))
            continue
        vorsteuer.append(Posten("buchung", str(b["id"]), b["text"], vst_cent=b["vst_abziehbar_cent"] or 0,
                                hinweis=B.VST_TEXT.get(b["vst_regel"], "")))
    return einnahmen, vorsteuer


def letzter_zeitraum(zeitraum: str) -> bool:
    return zeitraum.endswith("-12") or zeitraum.endswith("-Q4")


def sondervorauszahlung(con, skid: int, jahr: int) -> Optional[int]:
    r = con.execute("SELECT value_json FROM settings WHERE key=?", (f"svz:{skid}:{jahr}",)).fetchone()
    return json.loads(r[0]) if r else None


def sondervorauszahlung_setzen(con, skid: int, jahr: int, betrag: str, actor: str = audit.OWNER) -> None:
    cent = V.cent(betrag, "svz")
    if cent is None or cent < 0:
        raise S.Invalid({"svz": "Betrag laut Festsetzung des Finanzamts"})
    with DB.tx(con):
        con.execute("INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES (?,?,?)",
                    (f"svz:{skid}:{jahr}", json.dumps(cent), DB.now_utc()))
        audit.log(con, "sondervorauszahlung", actor=actor, tbl="steuerkonto", row_id=skid,
                  after={"jahr": jahr, "betrag_cent": cent})


def _rechnen(kat: dict, einnahmen: list[Posten], vorsteuer: list[Posten], svz: Optional[int]) -> list[Wert]:
    werte: list[Wert] = []
    steuer_summe = 0
    for f in kat["felder"]:
        art = f["art"]
        if art == "bemessungsgrundlage":
            posten = [p for p in einnahmen if p.hinweis.split("|")[0] == f["steuer"]]
            if not posten:
                werte.append(Wert(str(f["kz"]), f["text"], art, None, [], "keine Umsätze"))
                continue
            summe = sum(p.netto_cent for p in posten)
            wert = _runden(summe, kat["rundung"]["bemessungsgrundlage"])
            erl = f"Summe netto {V.euro(summe)}, volle Euro ohne Cent"
            if f.get("satz"):
                steuer = B.runden(Decimal(wert) * Decimal(f["satz"]) / 100)
                steuer_summe += steuer
                erl += (f"; Steuer {f['satz']} % davon {V.euro(steuer)} (in den Buchungen enthalten: "
                        f"{V.euro(sum(p.ust_cent for p in posten))})")
            werte.append(Wert(str(f["kz"]), f["text"], art, wert, posten, erl))
        elif art == "vorsteuer":
            summe = sum(p.vst_cent for p in vorsteuer)
            werte.append(Wert(str(f["kz"]), f["text"], art,
                              _runden(summe, kat["rundung"]["steuer"]) if vorsteuer else None, vorsteuer,
                              f"{len(vorsteuer)} Beleg(e)"))
        elif art == "sondervorauszahlung":
            werte.append(Wert(str(f["kz"]), f["text"], art, svz, [],
                              "deine Angabe (Festsetzung des Finanzamts)" if svz is not None else "entfällt"))
        elif art == "ergebnis":
            vst = sum(w.wert_cent or 0 for w in werte if w.art == "vorsteuer")
            abzug = svz or 0
            werte.append(Wert(str(f["kz"]), f["text"], art, steuer_summe - vst - abzug, [],
                              f"Umsatzsteuer {V.euro(steuer_summe)} abzüglich Vorsteuer {V.euro(vst)}"
                              + (f" und Sondervorauszahlung {V.euro(abzug)}" if svz is not None else "")))
        else:
            raise UstvaFehler(f"unbekannte Feldart {art!r} im Katalog")
    return werte


# ── confirming and filing ──────────────────────────────────────────────────────────────────────────────────────────

def faelle(con, skid: int, zeitraum: str) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM steuerfall WHERE steuerkonto_id=? AND art='ustva' AND "
                                         "zeitraum=? ORDER BY fassung", (skid, zeitraum))]


def aktueller_fall(con, skid: int, zeitraum: str) -> Optional[dict]:
    fs = [f for f in faelle(con, skid, zeitraum) if f["status"] != "ersetzt"]
    return fs[-1] if fs else None


def faelle_mit_beleg(con, beleg_id: int) -> list[dict]:
    """Confirmed or filed returns (current version) whose figures contain a booking of this receipt."""
    refs = {str(r[0]) for r in con.execute("SELECT id FROM buchung WHERE schluessel=?", (f"beleg:{beleg_id}",))}
    out = []
    for r in con.execute("SELECT DISTINCT steuerkonto_id, zeitraum FROM steuerfall WHERE art='ustva' "
                         "ORDER BY zeitraum, steuerkonto_id").fetchall():
        fall = aktueller_fall(con, r["steuerkonto_id"], r["zeitraum"])
        if fall and any(p["typ"] == "buchung" and p["ref"] in refs
                        for w in gespeicherte_werte(con, fall["id"]) for p in w["herleitung"]):
            out.append(fall)
    return out


def gespeicherte_werte(con, fid: int) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM steuerwert WHERE steuerfall_id=? ORDER BY id", (fid,)):
        d = dict(r)
        d["herleitung"] = json.loads(d["herleitung_json"])
        out.append(d)
    return out


def bestaetigen(con, skid: int, zeitraum: str, actor: str = audit.OWNER) -> int:
    B.ableiten(con)
    e = entwurf(con, skid, zeitraum)
    if not e.fertig:
        raise UstvaFehler("Der Entwurf hat noch offene Punkte: " + "; ".join(h.text for h in e.offen))
    with DB.tx(con):
        alt = aktueller_fall(con, skid, zeitraum)
        if alt and alt["werte_hash"] == e.hash():
            raise UstvaFehler("Diese Zahlen sind schon bestätigt.")
        berichtigt = 0
        fassung = 1
        if alt is not None:
            fassung = alt["fassung"] + 1
            if alt["status"] == "uebermittelt":
                berichtigt = 1
            else:
                con.execute("UPDATE steuerfall SET status='ersetzt' WHERE id=?", (alt["id"],))
            berichtigt = berichtigt or alt["berichtigt"]
        fid = con.execute("INSERT INTO steuerfall(steuerkonto_id, art, zeitraum, fassung, status, berichtigt, katalog, "
                          "werte_hash, bestaetigt_am, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (skid, "ustva", zeitraum, fassung, "bestaetigt", berichtigt, e.katalog["quelle"], e.hash(),
                           DB.now_utc(), DB.now_utc())).lastrowid
        for w in e.werte:
            con.execute("INSERT INTO steuerwert(steuerfall_id, kennzahl, wert_cent, herleitung_json, erlaeuterung) "
                        "VALUES (?,?,?,?,?)", (fid, w.kz, w.wert_cent,
                                               json.dumps([p.__dict__ for p in w.posten], ensure_ascii=False),
                                               w.erlaeuterung))
        audit.log(con, "ustva_bestaetigt", actor=actor, tbl="steuerfall", row_id=fid,
                  note=f"{e.steuerkonto['rt']} {zeitraum}, Fassung {fassung}"
                       + (" (berichtigte Anmeldung)" if berichtigt else ""))
    return fid


def als_uebermittelt(con, fid: int, am: str, actor: str = audit.OWNER) -> None:
    """Only the owner marks a return as filed (Grundregel 2: the cockpit sends nothing)."""
    try:
        tag = date.fromisoformat(am)
    except ValueError:
        raise S.Invalid({"am": "Datum als JJJJ-MM-TT"})
    if tag > date.today():
        raise S.Invalid({"am": "liegt in der Zukunft"})
    with DB.tx(con):
        r = con.execute("SELECT * FROM steuerfall WHERE id=? AND status='bestaetigt'", (fid,)).fetchone()
        if r is None:
            raise S.Invalid({"am": "nur eine bestätigte, noch nicht übermittelte Fassung"})
        con.execute("UPDATE steuerfall SET status='uebermittelt', uebermittelt_am=? WHERE id=?", (tag.isoformat(), fid))
        audit.log(con, "ustva_uebermittelt", actor=actor, tbl="steuerfall", row_id=fid, note=f"am {tag.isoformat()}")


def uebersicht(con, heute: Optional[date] = None, anzahl: int = 6) -> list[dict]:
    heute = heute or date.today()
    out = []
    for sk in con.execute("SELECT s.*, r.kuerzel AS rt FROM steuerkonto s JOIN rechtstraeger r ON "
                          "r.id=s.rechtstraeger_id WHERE s.archiviert_am IS NULL AND s.ust_zeitraum IN "
                          "('monat','quartal') ORDER BY r.kuerzel"):
        sk = dict(sk)
        zeilen = []
        for z in zeitraeume(sk, heute, anzahl):
            fall = aktueller_fall(con, sk["id"], z)
            zeilen.append({"zeitraum": z, "fall": fall})
        out.append({"steuerkonto": sk, "zeitraeume": zeilen})
    return out


def hinweise(con, heute: Optional[date] = None) -> list[S.Hinweis]:
    out = []
    for r in con.execute("SELECT f.*, r.kuerzel AS rt FROM steuerfall f JOIN steuerkonto s ON s.id=f.steuerkonto_id "
                         "JOIN rechtstraeger r ON r.id=s.rechtstraeger_id WHERE f.status='bestaetigt'"):
        out.append(S.Hinweis(f"UStVA {r['rt']} {r['zeitraum']}: bestätigt, aber noch nicht als übermittelt markiert",
                             f"/ustva/{r['steuerkonto_id']}/{r['zeitraum']}"))
    return out
