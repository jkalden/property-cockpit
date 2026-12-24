"""Rent control: what each lease should bring in per month, what came in, and what is missing.

- The target ("Soll") of a month comes from the lease terms valid on the 1st of that month: net rent plus service
  charges, plus 19 % VAT on both when the lease is subject to VAT. If any part is "unklar", the target is unclear and
  the cockpit says so instead of guessing.
- What came in ("Ist") is the sum of CONFIRMED assignments of bank lines to that lease and month. Rules only propose
  an assignment; the owner confirms it (one by one, or all clear ones with one click).
- A rule proposes only when the payer is known (an IBAN the owner has confirmed for this lease before, or the tenant's
  name in the payer field) AND the amount equals an open month's target exactly. The month is the one the purpose
  names, else the oldest open one of the booking month and the month before (§ 366 Abs. 2 BGB); the following month
  only when the purpose names it. Anything else stays unassigned and goes to the review list: partial payments,
  lump sums, unknown payers, two leases that fit equally.
- For accounts without an import (access "manuell" or no account set), the owner answers per lease and month:
  received / not received / partly (with amount).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from . import audit
from . import db as DB
from . import stammdaten as S
from . import vertraege as V

UST = Decimal("0.19")


def monat_add(monat: str, n: int) -> str:
    y, m = int(monat[:4]), int(monat[5:7])
    y, m = divmod((y * 12 + m - 1) + n, 12)
    return f"{y:04d}-{m + 1:02d}"


def monate(bis: str, anzahl: int) -> list[str]:
    return [monat_add(bis, -i) for i in range(anzahl - 1, -1, -1)]


def _check_monat(monat: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", monat or ""):
        raise S.Invalid({"monat": "Monat als JJJJ-MM"})
    return monat


@dataclass
class Soll:
    betrag_cent: Optional[int]
    grund: str = ""          # why it is unclear
    text: str = ""           # how it was computed

    @property
    def klar(self) -> bool:
        return self.betrag_cent is not None


def soll(con, vid: int, monat: str) -> Soll:
    b = V.bedingung_am(con, vid, f"{monat}-01")
    if b is None:
        return Soll(None, "keine Bedingungen für diesen Monat")
    if b["nettomiete_cent"] is None:
        return Soll(None, "Nettomiete unklar")
    if b["nebenkosten_cent"] is None:
        return Soll(None, "Nebenkosten unklar (0 eintragen, wenn keine vereinbart sind)")
    netto = b["nettomiete_cent"] + b["nebenkosten_cent"]
    if b["ust"] == "nein":
        return Soll(netto, text="Nettomiete + Nebenkosten")
    if b["ust"] == "ja":
        brutto = int((Decimal(netto) * (1 + UST)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        return Soll(brutto, text="(Nettomiete + Nebenkosten) zzgl. 19 % USt")
    return Soll(None, "Umsatzsteuer unklar")


def faellig_am(con, vid: int, monat: str) -> date:
    b = V.bedingung_am(con, vid, f"{monat}-01")
    y, m = int(monat[:4]), int(monat[5:7])
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    if b and b["faellig_tag"]:
        return min(date(y, m, 1).replace(day=min(b["faellig_tag"], last.day)), last)
    return last


def verfolgt_ab(con) -> str:
    """First month the cockpit checks. Months before it are not judged: without their bank lines every one would
    look unpaid, and the first real payment would be proposed for the wrong month. Default: the month the deadline
    tracking starts (the data folder's first day); the owner can change it on "Betrieb"."""
    r = con.execute("SELECT value_json FROM settings WHERE key='mieten_ab'").fetchone()
    if r:
        try:
            return _check_monat(json.loads(r[0]))
        except (S.Invalid, ValueError, TypeError):
            pass
    from . import fristen
    return fristen.verfolgt_ab(con).strftime("%Y-%m")


def _laeuft(v: dict, monat: str) -> bool:
    first = f"{monat}-01"
    last = monat_add(monat, 1) + "-01"
    return (not v["beginn"] or v["beginn"] < last) and (not v["ende"] or v["ende"] >= first)


def modus(con, v: dict) -> str:
    """'import' when the lease's account is read from bank lines, else 'abfrage' (the owner answers)."""
    if not v.get("konto_id"):
        return "abfrage"
    k = con.execute("SELECT zugriff FROM konto WHERE id=?", (v["konto_id"],)).fetchone()
    return "import" if k and k["zugriff"] in ("csv", "fints") else "abfrage"


def ist(con, vid: int, monat: str) -> int:
    return con.execute("SELECT coalesce(sum(betrag_cent), 0) FROM zuordnung WHERE vertrag_id=? AND monat=? AND "
                       "storniert_am IS NULL AND bestaetigt_am IS NOT NULL", (vid, monat)).fetchone()[0]


@dataclass
class Zelle:
    monat: str
    status: str               # bezahlt, teilweise, offen, ueberzahlt, nicht_faellig, soll_unklar, abfrage,
    #                           eingegangen, nicht_eingegangen, ausserhalb
    soll: Soll
    ist_cent: int
    differenz_cent: int = 0


def zelle(con, v: dict, monat: str, heute: Optional[date] = None, start: Optional[str] = None) -> Zelle:
    heute = heute or date.today()
    if not _laeuft(v, monat) or monat < (start or verfolgt_ab(con)):
        return Zelle(monat, "ausserhalb", Soll(None), 0)
    s = soll(con, v["id"], monat)
    due = faellig_am(con, v["id"], monat)
    if modus(con, v) == "abfrage":
        a = con.execute("SELECT * FROM soll_bestaetigung WHERE vertrag_id=? AND monat=?", (v["id"], monat)).fetchone()
        if a is None:
            return Zelle(monat, "nicht_faellig" if heute <= due else "abfrage", s, 0)
        betrag = a["betrag_cent"] if a["status"] == "teilweise" else (s.betrag_cent or 0) if a["status"] == \
            "eingegangen" else 0
        diff = (s.betrag_cent - betrag) if s.klar else 0
        return Zelle(monat, a["status"], s, betrag, diff)
    got = ist(con, v["id"], monat)
    if not s.klar:
        return Zelle(monat, "soll_unklar", s, got)
    diff = s.betrag_cent - got
    if diff == 0:
        st = "bezahlt"
    elif got == 0:
        st = "nicht_faellig" if heute <= due else "offen"
    elif diff > 0:
        st = "teilweise"
    else:
        st = "ueberzahlt"
    return Zelle(monat, st, s, got, diff)


def uebersicht(con, bis_monat: str, anzahl: int = 12, heute: Optional[date] = None) -> list[dict]:
    out = []
    start = verfolgt_ab(con)
    for v in V.liste(con):
        cells = [zelle(con, v, m, heute, start) for m in monate(bis_monat, anzahl)]
        rueck = sum(c.differenz_cent for c in cells if c.status in ("offen", "teilweise", "nicht_eingegangen")
                    and c.differenz_cent > 0)
        out.append({"v": v, "modus": modus(con, v), "zellen": cells, "rueckstand_cent": rueck})
    return out


# ── bank lines and assignments ─────────────────────────────────────────────────────────────────────────────────────

def _norm(s: Optional[str]) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\((erfunden|demo)\)", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _iban(s: Optional[str]) -> str:
    return re.sub(r"\s+", "", (s or "").upper())


def zweck_monat(zweck: Optional[str]) -> Optional[str]:
    """The month a purpose text names ("Miete 11/2026", "Miete 11.2026", "Miete 2026-11"), if exactly one."""
    found = {f"{int(y):04d}-{int(m):02d}" for m, y in re.findall(r"\b(0?[1-9]|1[0-2])[/.](20\d{2})\b", zweck or "")}
    found |= {f"{y}-{m}" for y, m in re.findall(r"\b(20\d{2})-(0[1-9]|1[0-2])\b", zweck or "")}
    return found.pop() if len(found) == 1 else None


def zugeordnet(con, uid: int) -> int:
    return con.execute("SELECT coalesce(sum(betrag_cent), 0) FROM zuordnung WHERE umsatz_id=? AND storniert_am IS "
                       "NULL", (uid,)).fetchone()[0]


def offene_umsaetze(con) -> list[dict]:
    """Incoming lines not (fully) assigned and not set aside."""
    out = []
    for u in con.execute("SELECT u.*, k.bezeichnung AS konto FROM umsatz u JOIN konto k ON k.id=u.konto_id "
                         "WHERE u.betrag_cent > 0 AND u.ignoriert_grund IS NULL ORDER BY u.buchungstag DESC, u.id"):
        rest = u["betrag_cent"] - zugeordnet(con, u["id"])
        if rest > 0:
            out.append({**dict(u), "rest_cent": rest})
    return out


def bekannte_ibans(con, vid: int) -> set[str]:
    return {_iban(r[0]) for r in con.execute(
        "SELECT DISTINCT u.gegen_iban FROM zuordnung z JOIN umsatz u ON u.id=z.umsatz_id WHERE z.vertrag_id=? AND "
        "z.storniert_am IS NULL AND z.bestaetigt_am IS NOT NULL AND u.gegen_iban IS NOT NULL", (vid,)) if r[0]}


@dataclass
class Vorschlag:
    umsatz: dict
    vertrag: dict
    monat: str
    betrag_cent: int
    grund: str


def vorschlaege(con, heute: Optional[date] = None) -> tuple[list[Vorschlag], dict[int, str]]:
    """Clear proposals, and for the other open lines why there is none."""
    leases = [v for v in V.liste(con) if modus(con, v) == "import"]
    names = {}
    for v in leases:
        if v["mieter_id"]:
            names[v["id"]] = _norm(con.execute("SELECT name FROM partei WHERE id=?", (v["mieter_id"],)).fetchone()[0])
    ibans = {v["id"]: bekannte_ibans(con, v["id"]) for v in leases}
    start = verfolgt_ab(con)
    out, warum = [], {}
    taken: set[tuple[int, str]] = set()
    for u in sorted(offene_umsaetze(con), key=lambda x: (x["buchungstag"], x["id"])):
        if u["rest_cent"] != u["betrag_cent"]:
            warum[u["id"]] = "teilweise zugeordnet"
            continue
        bm = u["buchungstag"][:7]
        hits = []
        for v in leases:
            if v["konto_id"] != u["konto_id"]:
                continue
            payer_iban = _iban(u["gegen_iban"])
            tenant = set(names.get(v["id"], "").split())
            if payer_iban and payer_iban in ibans[v["id"]]:
                how = "bekannte IBAN des Mieters"
            elif tenant and tenant <= set(_norm(u["gegenseite"]).split()):
                how = "Name des Mieters im Auftraggeber"
            else:
                continue
            # the booking month and the one before; the month after only when the purpose names it (a payment
            # without a month is never pushed forward into a month the cockpit may not track yet)
            named = zweck_monat(u["zweck"])
            window = [monat_add(bm, -1), bm] + ([monat_add(bm, 1)] if named == monat_add(bm, 1) else [])
            order = ([named] if named in window else []) + [m for m in window if m != named]
            for m in order:
                z = zelle(con, v, m, heute or date.fromisoformat(u["buchungstag"]), start)
                if (v["id"], m) in taken or z.status not in ("offen", "nicht_faellig"):
                    continue
                if z.soll.klar and z.soll.betrag_cent == u["betrag_cent"]:
                    hits.append((v, m, how + (", Monat laut Verwendungszweck" if m == named else
                                              ", ältester offener Monat (§ 366 Abs. 2 BGB)")))
                    break
        if len(hits) == 1:
            v, m, how = hits[0]
            taken.add((v["id"], m))
            out.append(Vorschlag(u, v, m, u["betrag_cent"], f"{how}, Betrag = Soll"))
        elif len(hits) > 1:
            warum[u["id"]] = "mehrdeutig: " + ", ".join(f"{v['kuerzel']} {m}" for v, m, _ in hits)
        else:
            warum[u["id"]] = "kein Vertrag passt eindeutig (Auftraggeber unbekannt oder Betrag ≠ Soll)"
    return out, warum


def zuordnen(con, uid: int, vid: int, monat: str, betrag: str | int, quelle: str = "hand",
             actor: str = audit.OWNER) -> int:
    _check_monat(monat)
    u = con.execute("SELECT * FROM umsatz WHERE id=?", (uid,)).fetchone()
    if u is None or V.get(con, vid) is None:
        raise S.Invalid({"vertrag_id": "unbekannt"})
    cent = betrag if isinstance(betrag, int) else V.cent(betrag, "betrag")
    if not cent or cent <= 0:
        raise S.Invalid({"betrag": "Betrag größer 0 nötig"})
    if u["ignoriert_grund"]:
        raise S.Invalid({"betrag": "der Umsatz ist als „keine Miete“ markiert"})
    if zugeordnet(con, uid) + cent > u["betrag_cent"]:
        raise S.Invalid({"betrag": "mehr als der noch nicht zugeordnete Rest des Umsatzes"})
    with DB.tx(con):
        zid = con.execute("INSERT INTO zuordnung(umsatz_id, vertrag_id, monat, betrag_cent, quelle, bestaetigt_am, "
                          "created_at) VALUES (?,?,?,?,?,?,?)",
                          (uid, vid, monat, cent, quelle, DB.now_utc(), DB.now_utc())).lastrowid
        audit.log(con, "zuordnung", actor=actor, tbl="umsatz", row_id=uid,
                  after={"vertrag_id": vid, "monat": monat, "betrag_cent": cent, "quelle": quelle})
    return zid


def storno(con, zid: int, grund: str, actor: str = audit.OWNER) -> None:
    if not grund.strip():
        raise S.Invalid({"grund": "bitte einen Grund angeben"})
    with DB.tx(con):
        r = con.execute("SELECT umsatz_id FROM zuordnung WHERE id=? AND storniert_am IS NULL", (zid,)).fetchone()
        if r is None:
            raise S.Invalid({"grund": "schon storniert oder unbekannt"})
        con.execute("UPDATE zuordnung SET storniert_am=?, storno_grund=? WHERE id=?",
                    (DB.now_utc(), grund.strip(), zid))
        audit.log(con, "zuordnung_storno", actor=actor, tbl="umsatz", row_id=r[0],
                  after={"zuordnung_id": zid, "grund": grund.strip()})


def ignorieren(con, uid: int, grund: str, actor: str = audit.OWNER) -> None:
    if not grund.strip():
        raise S.Invalid({"grund": "bitte angeben, was der Umsatz ist"})
    if zugeordnet(con, uid):
        raise S.Invalid({"grund": "der Umsatz ist schon (teilweise) zugeordnet"})
    with DB.tx(con):
        con.execute("UPDATE umsatz SET ignoriert_grund=? WHERE id=?", (grund.strip(), uid))
        audit.log(con, "umsatz_keine_miete", actor=actor, tbl="umsatz", row_id=uid, note=grund.strip())


def keine_miete(con, limit: int = 50) -> list[dict]:
    """Incoming lines set aside as "keine Miete", newest first."""
    return [dict(u) for u in con.execute("SELECT * FROM umsatz WHERE betrag_cent > 0 AND ignoriert_grund IS NOT NULL "
                                         "ORDER BY buchungstag DESC, id DESC LIMIT ?", (limit,))]


def ignorieren_zuruecknehmen(con, uid: int, grund: str, actor: str = audit.OWNER) -> None:
    if not grund.strip():
        raise S.Invalid({"zurueck": "bitte einen Grund angeben"})
    with DB.tx(con):
        u = con.execute("SELECT ignoriert_grund FROM umsatz WHERE id=?", (uid,)).fetchone()
        if u is None or u["ignoriert_grund"] is None:
            raise S.Invalid({"zurueck": "der Umsatz ist nicht als „keine Miete“ abgelegt"})
        b = con.execute("SELECT id FROM beleg WHERE bezahlt_umsatz_id=? AND storniert_am IS NULL", (uid,)).fetchone()
        if b:
            raise S.Invalid({"zurueck": f"der Umsatz ist die Zahlung zu Beleg {b[0]}; dort den Zahltag ändern"})
        con.execute("UPDATE umsatz SET ignoriert_grund=NULL WHERE id=?", (uid,))
        audit.log(con, "umsatz_keine_miete_zurueck", actor=actor, tbl="umsatz", row_id=uid,
                  before={"grund": u["ignoriert_grund"]}, note=grund.strip())


def abfrage(con, vid: int, monat: str, status: str, betrag: str = "", notiz: str = "",
            actor: str = audit.OWNER) -> None:
    _check_monat(monat)
    if status not in ("eingegangen", "nicht_eingegangen", "teilweise", "zuruecksetzen"):
        raise S.Invalid({"status": "unbekannter Wert"})
    cent = V.cent(betrag, "betrag") if status == "teilweise" else None
    if status == "teilweise" and not cent:
        raise S.Invalid({"betrag": "bei „teilweise“ den eingegangenen Betrag angeben"})
    with DB.tx(con):
        con.execute("DELETE FROM soll_bestaetigung WHERE vertrag_id=? AND monat=?", (vid, monat))
        if status != "zuruecksetzen":
            con.execute("INSERT INTO soll_bestaetigung(vertrag_id, monat, status, betrag_cent, notiz, created_at) "
                        "VALUES (?,?,?,?,?,?)", (vid, monat, status, cent, notiz.strip() or None, DB.now_utc()))
        audit.log(con, "mieteingang_abfrage", actor=actor, tbl="vertrag", row_id=vid,
                  after={"monat": monat, "status": status, "betrag_cent": cent})


def hinweise(con, heute: Optional[date] = None) -> list[S.Hinweis]:
    heute = heute or date.today()
    out = []
    props, _ = vorschlaege(con, heute)
    wartet = {(p.vertrag["id"], p.monat) for p in props}
    if props:
        out.append(S.Hinweis(f"{len(props)} Zahlung(en) warten auf deine Bestätigung", "/mieten"))
    n = len(offene_umsaetze(con)) - len({p.umsatz["id"] for p in props})
    if n:
        out.append(S.Hinweis(f"{n} Zahlungseingang/-eingänge ohne Vorschlag: bitte selbst zuordnen", "/mieten"))
    bis = heute.strftime("%Y-%m")
    for row in uebersicht(con, bis, 3, heute):
        k = row["v"]["kuerzel"]
        for c in row["zellen"]:
            if (row["v"]["id"], c.monat) in wartet:
                continue                                  # the money is there, only the confirmation is missing
            if c.status in ("offen", "nicht_eingegangen"):
                out.append(S.Hinweis(f"{k}: Miete {c.monat} nicht eingegangen", "/mieten"))
            elif c.status == "teilweise":
                out.append(S.Hinweis(f"{k}: Miete {c.monat} nur teilweise ({V.euro(c.differenz_cent)} fehlen)",
                                     "/mieten"))
            elif c.status == "ueberzahlt":
                out.append(S.Hinweis(f"{k}: Miete {c.monat} überzahlt ({V.euro(-c.differenz_cent)} zu viel)",
                                     "/mieten"))
            elif c.status == "abfrage":
                out.append(S.Hinweis(f"{k}: Mieteingang {c.monat} bitte bestätigen", "/mieten"))
            elif c.status == "soll_unklar":
                out.append(S.Hinweis(f"{k}: Soll {c.monat} unklar ({c.soll.grund})", f"/vertraege/{row['v']['id']}"))
    return out
