"""The inbox, part 3: the owner decides. Accepting a card creates exactly one thing (a receipt, a task, an
appointment, or a filed document) from the values in the form, which the owner may have changed; the card keeps the
proposal as it was, so the audit log shows both."""
from __future__ import annotations

import json
from datetime import date
from typing import Any

from . import audit
from . import db as DB
from . import stammdaten as S
from . import vertraege as V

ABLAGE_ARTEN = (("brief", "Brief"), ("bescheid", "Bescheid"), ("vertrag", "Vertrag"), ("information", "Information"),
                ("werbung", "Werbung"), ("sonstiges", "sonstiges"))


def karte(con, eid: int) -> dict:
    r = con.execute("SELECT e.*, d.form, d.mime, d.text, d.text_quelle, d.zweifel_json, d.erfasst_am, d.dateiname, "
                    "d.rel_pfad, d.quelle, d.mail_id, m.absender AS mail_von, m.betreff AS mail_betreff "
                    "FROM eingang e JOIN dokument d ON d.id=e.dokument_id LEFT JOIN mail m ON m.id=d.mail_id "
                    "WHERE e.id=?", (eid,)).fetchone()
    if r is None:
        raise KeyError(eid)
    k = dict(r)
    k["vorschlag"] = json.loads(k["vorschlag_json"])
    k["pruefungen"] = json.loads(k["pruefungen_json"] or "[]")
    k["zweifel"] = json.loads(k["zweifel_json"] or "[]")
    return k


def offene(con) -> list[dict]:
    return [karte(con, r[0]) for r in con.execute("SELECT id FROM eingang WHERE status='offen' ORDER BY id")]


def _ust(f: dict) -> list[dict]:
    out = []
    for i in range(3):
        satz, betrag = (f.get(f"ust_satz_{i}") or "").strip(), (f.get(f"ust_betrag_{i}") or "").strip()
        if not satz and not betrag:
            continue
        if satz not in ("7", "19"):
            raise S.Invalid({f"ust_satz_{i}": "7 oder 19"})
        c = V.cent(betrag.lstrip("-"), f"ust_betrag_{i}")
        if c is None:
            raise S.Invalid({f"ust_betrag_{i}": "Betrag fehlt"})
        out.append({"satz": int(satz), "betrag_cent": -c if betrag.startswith("-") else c})
    return out


def _ref(con, raw: Any, ent: str, name: str):
    raw = (raw or "").strip() if isinstance(raw, str) else raw
    if not raw:
        return None
    if not str(raw).isdigit() or not S._ref_exists(con, ent, int(raw)):
        raise S.Invalid({name: "unbekannt"})
    return int(raw)


def annehmen(con, eid: int, art: str, f: dict, actor: str = audit.OWNER) -> tuple[str, int]:
    k = karte(con, eid)
    if k["status"] != "offen":
        raise S.Invalid({"art": "diese Karte ist schon entschieden"})
    if art not in ("beleg", "aufgabe", "termin", "ablage"):
        raise S.Invalid({"art": "bitte eine Art wählen"})
    did = k["dokument_id"]
    objekt_id = _ref(con, f.get("objekt_id"), "objekt", "objekt_id")
    with DB.tx(con):
        if art == "beleg":
            brutto_raw = (f.get("brutto") or "").strip()
            c = V.cent(brutto_raw.lstrip("-"), "brutto")
            if c is None:
                raise S.Invalid({"brutto": "Gesamtbetrag nötig"})
            brutto = -c if brutto_raw.startswith("-") else c
            datum = V._date(f.get("datum"), "datum")
            rid = con.execute("INSERT INTO beleg(dokument_id, datum, aussteller, brutto_cent, ust_json, "
                              "rechtstraeger_id, objekt_id, kategorie, notiz, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (did, datum, (f.get("absender") or "").strip() or None, brutto,
                               json.dumps(_ust(f)), _ref(con, f.get("rechtstraeger_id"), "rechtstraeger",
                                                         "rechtstraeger_id"),
                               objekt_id, (f.get("kategorie") or "").strip() or None,
                               (f.get("notiz") or "").strip() or None, DB.now_utc())).lastrowid
            tbl = "beleg"
        elif art == "aufgabe":
            rid = S.create(con, "aufgabe", {"titel": f.get("titel", ""), "faellig_am": f.get("faellig_am", ""),
                                            "beschreibung": f.get("notiz", ""), "objekt_id": str(objekt_id or ""),
                                            "status": "offen"}, actor=actor)
            con.execute("UPDATE aufgabe SET dokument_id=? WHERE id=?", (did, rid))
            tbl = "aufgabe"
        elif art == "termin":
            if not (f.get("faellig_am") or "").strip():
                raise S.Invalid({"faellig_am": "ein Termin braucht einen Tag"})
            rid = S.create(con, "termin", {"titel": f.get("titel", ""), "datum": f.get("faellig_am", ""),
                                           "uhrzeit": f.get("uhrzeit", ""), "ort": f.get("ort", ""),
                                           "notiz": f.get("notiz", "")}, actor=actor)
            con.execute("UPDATE termin SET dokument_id=? WHERE id=?", (did, rid))
            tbl = "termin"
        else:
            ablage = (f.get("ablage_art") or "information").strip()
            if ablage not in dict(ABLAGE_ARTEN):
                raise S.Invalid({"ablage_art": "unbekannt"})
            con.execute("UPDATE dokument SET ablage_art=?, absender=?, objekt_id=?, notiz=?, updated_at=? WHERE id=?",
                        (ablage, (f.get("absender") or "").strip() or None, objekt_id,
                         (f.get("notiz") or "").strip() or None, DB.now_utc(), did))
            rid, tbl = did, "dokument"
        con.execute("UPDATE eingang SET status='angenommen', ergebnis_tbl=?, ergebnis_id=?, entschieden_am=? "
                    "WHERE id=?", (tbl, rid, DB.now_utc(), eid))
        con.execute("UPDATE dokument SET status='erledigt', updated_at=? WHERE id=?", (DB.now_utc(), did))
        audit.log(con, "eingang_annehmen", actor=actor, tbl="eingang", row_id=eid,
                  before={"vorschlag": k["art"]}, after={"art": art, "ergebnis": f"{tbl}:{rid}"})
    return tbl, rid


def verwerfen(con, eid: int, grund: str, actor: str = audit.OWNER) -> None:
    if not grund.strip():
        raise S.Invalid({"grund": "bitte einen Grund angeben"})
    k = karte(con, eid)
    if k["status"] != "offen":
        raise S.Invalid({"grund": "diese Karte ist schon entschieden"})
    with DB.tx(con):
        con.execute("UPDATE eingang SET status='verworfen', grund=?, entschieden_am=? WHERE id=?",
                    (grund.strip(), DB.now_utc(), eid))
        con.execute("UPDATE dokument SET status='verworfen', updated_at=? WHERE id=?", (DB.now_utc(), k["dokument_id"]))
        audit.log(con, "eingang_verwerfen", actor=actor, tbl="eingang", row_id=eid, note=grund.strip())


def belege(con, limit: int = 200) -> list[dict]:
    out = []
    for r in con.execute("SELECT b.*, o.kuerzel AS objekt, r.kuerzel AS rt FROM beleg b LEFT JOIN objekt o ON "
                         "o.id=b.objekt_id LEFT JOIN rechtstraeger r ON r.id=b.rechtstraeger_id WHERE b.storniert_am "
                         "IS NULL ORDER BY coalesce(b.datum, '') DESC, b.id DESC LIMIT ?", (limit,)):
        d = dict(r)
        d["ust"] = json.loads(d["ust_json"] or "[]")
        out.append(d)
    return out


def euro_input(c) -> str:
    if c is None:
        return ""
    s = V.euro_input(abs(c))
    return f"-{s}" if c < 0 else s


def heute() -> str:
    return date.today().isoformat()
