"""Leases in the cockpit: who rents which units, from when, for how much.

- A lease (`vertrag`) links a tenant (`partei`), the landlord (`rechtstraeger`) and one or more units.
  `art` says whether there is a written contract; "ohne_vertrag" covers a tenancy agreed only orally.
- Rent and service charges live in `vertragsbedingung`, each row valid from a date on. What applies on a day is the
  latest row starting on or before it. A wrong row is cancelled with a reason, never deleted or overwritten.
- Values taken over from lease-desk keep their quote, page and the file's SHA-256 (`vertrag_beleg`). Only values
  lease-desk accepted are proposed; the owner confirms the whole form (PLAN.md section 4.6).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from . import audit
from . import db as DB
from . import leasedesk as LD
from . import stammdaten as S

ART = (("schriftlich", "schriftlicher Vertrag"), ("ohne_vertrag", "ohne schriftlichen Vertrag"), ("unklar", "unklar"))
ANPASSUNG = (("keine", "keine"), ("staffel", "Staffelmiete"), ("index", "Indexmiete"), ("sonstige", "sonstige"),
             ("unklar", "unklar"))


def cent(raw: Any, name: str) -> Optional[int]:
    """Euro input ("1.234,56", "4686.00", "950") -> cents; empty -> None (unklar)."""
    if raw is None or str(raw).strip() == "":
        return None
    try:
        d = S.parse_decimal(str(raw).replace("€", "").strip())
    except InvalidOperation:
        raise S.Invalid({name: "kein Betrag"})
    if d != d.quantize(Decimal("0.01")):
        raise S.Invalid({name: "höchstens zwei Nachkommastellen"})
    return int(d * 100)


def euro(c: Optional[int]) -> str:
    if c is None:
        return ""
    s = f"{c / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


def euro_input(c: Optional[int]) -> str:
    return "" if c is None else f"{c // 100},{c % 100:02d}"


def _date(raw: Any, name: str) -> Optional[str]:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return S.parse_date(str(raw))
    except ValueError:
        raise S.Invalid({name: "kein gültiges Datum"})


def _choice(raw: Any, choices, name: str, default: str = "unklar") -> str:
    v = (raw or "").strip() or default
    if v not in dict(choices):
        raise S.Invalid({name: "unbekannter Wert"})
    return v


# ── leases ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _clean_vertrag(con, f: dict) -> dict:
    errors = {}
    out: dict[str, Any] = {}
    out["kuerzel"] = (f.get("kuerzel") or "").strip()
    if not out["kuerzel"]:
        errors["kuerzel"] = "Pflichtfeld"
    for key, ent in (("mieter_id", "partei"), ("vermieter_id", "rechtstraeger"), ("konto_id", "konto")):
        raw = (f.get(key) or "").strip()
        if raw:
            if not raw.isdigit() or not S._ref_exists(con, ent, int(raw)):
                errors[key] = "unbekannt"
            else:
                out[key] = int(raw)
        else:
            out[key] = None
    for key in ("beginn", "ende"):
        try:
            out[key] = _date(f.get(key), key)
        except S.Invalid as e:
            errors.update(e.errors)
    if out.get("beginn") and out.get("ende") and out["beginn"] > out["ende"]:
        errors["ende"] = "liegt vor dem Beginn"
    try:
        out["art"] = _choice(f.get("art"), ART, "art")
        out["status"] = _choice(f.get("status"), S.STATUS, "status")
    except S.Invalid as e:
        errors.update(e.errors)
    out["notiz"] = (f.get("notiz") or "").strip() or None
    if errors:
        raise S.Invalid(errors)
    return out


def _einheiten(con, ids) -> list[int]:
    out = []
    for raw in ids or []:
        if str(raw).isdigit() and S._ref_exists(con, "einheit", int(raw)):
            out.append(int(raw))
        else:
            raise S.Invalid({"einheiten": "unbekannte Einheit"})
    return sorted(set(out))


def _mieter_neu(con, f: dict, actor: str) -> None:
    """A new tenant typed into the lease form becomes a party first."""
    name = (f.get("mieter_neu") or "").strip()
    if name and not (f.get("mieter_id") or "").strip():
        f["mieter_id"] = str(S.create(con, "partei", {"art": "mieter", "name": name}, actor=actor))


def create(con, f: dict, einheit_ids, bedingung: Optional[dict] = None, belege: list | None = None,
           stufen: list | None = None, ld: Optional[tuple[str, str]] = None, actor: str = audit.OWNER) -> int:
    f = dict(f)
    vals = _clean_vertrag(con, f)
    ein = _einheiten(con, einheit_ids)
    bed = _clean_bedingung(bedingung or {}, default_ab=vals.get("beginn")) if bedingung else None
    st = [_clean_bedingung(s, default_ab=None) for s in (stufen or [])]
    now = DB.now_utc()
    with DB.tx(con):
        _mieter_neu(con, f, actor)
        if f.get("mieter_id"):
            vals["mieter_id"] = int(f["mieter_id"])
        if ld:
            vals["ld_doc_id"], vals["ld_sha256"] = ld
        vals.update(created_at=now, updated_at=now)
        try:
            vid = con.execute(f"INSERT INTO vertrag({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                              tuple(vals.values())).lastrowid
        except Exception as e:
            if "UNIQUE" in str(e):
                raise S.Invalid({"kuerzel": "schon vergeben"}) from e
            raise
        for eid in ein:
            con.execute("INSERT INTO vertrag_einheit(vertrag_id, einheit_id) VALUES (?,?)", (vid, eid))
        audit.log(con, "anlegen", actor=actor, tbl="vertrag", row_id=vid,
                  after={k: v for k, v in vals.items() if k not in ("created_at", "updated_at")} | {"einheiten": ein})
        for b in ([bed] if bed else []) + st:
            _insert_bedingung(con, vid, b, actor)
        for bl in belege or []:
            con.execute("INSERT INTO vertrag_beleg(vertrag_id, feld, wert, zitat, seiten, ld_doc_id, ld_sha256, "
                        "ld_status, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (vid, bl["feld"], bl["wert"], bl["zitat"], bl["seiten"], bl["ld_doc_id"], bl["ld_sha256"],
                         bl["ld_status"], now))
    return vid


def update(con, vid: int, f: dict, actor: str = audit.OWNER) -> dict:
    """Change the given fields; a field missing from `f` keeps its value, an empty one is cleared."""
    before = get(con, vid)
    if before is None:
        raise KeyError(vid)
    f = dict(f)
    with DB.tx(con):
        _mieter_neu(con, f, actor)                 # before the merge: the stored tenant would hide the new one
        vals = _clean_vertrag(con, {k: str(v) for k, v in before.items() if v is not None} | f)
        changed = {k: (before[k], v) for k, v in vals.items() if before[k] != v}
        if changed:
            sets = ", ".join(f"{k}=?" for k in changed) + ", updated_at=?"
            try:
                con.execute(f"UPDATE vertrag SET {sets} WHERE id=?", (*[v for _, v in changed.values()],
                                                                      DB.now_utc(), vid))
            except Exception as e:
                if "UNIQUE" in str(e):
                    raise S.Invalid({"kuerzel": "schon vergeben"}) from e
                raise
            audit.log(con, "aendern", actor=actor, tbl="vertrag", row_id=vid,
                      before={k: b for k, (b, _) in changed.items()}, after={k: a for k, (_, a) in changed.items()})
    return changed


def set_einheiten(con, vid: int, einheit_ids, actor: str = audit.OWNER) -> None:
    new = _einheiten(con, einheit_ids)
    old = [r[0] for r in con.execute("SELECT einheit_id FROM vertrag_einheit WHERE vertrag_id=? ORDER BY einheit_id",
                                     (vid,))]
    if new == old:
        return
    with DB.tx(con):
        con.execute("DELETE FROM vertrag_einheit WHERE vertrag_id=?", (vid,))
        for eid in new:
            con.execute("INSERT INTO vertrag_einheit(vertrag_id, einheit_id) VALUES (?,?)", (vid, eid))
        audit.log(con, "einheiten", actor=actor, tbl="vertrag", row_id=vid, before=old, after=new)


def archive(con, vid: int, actor: str = audit.OWNER) -> None:
    with DB.tx(con):
        if con.execute("UPDATE vertrag SET archiviert_am=?, updated_at=? WHERE id=? AND archiviert_am IS NULL",
                       (DB.now_utc(), DB.now_utc(), vid)).rowcount:
            audit.log(con, "archivieren", actor=actor, tbl="vertrag", row_id=vid)


def get(con, vid: int) -> Optional[dict]:
    r = con.execute("SELECT * FROM vertrag WHERE id=?", (vid,)).fetchone()
    return dict(r) if r else None


# ── terms, valid from a date on ────────────────────────────────────────────────────────────────────────────────────

def _clean_bedingung(f: dict, default_ab: Optional[str]) -> dict:
    errors = {}
    out: dict[str, Any] = {}
    for key, fn in (("gueltig_ab", lambda v: _date(v, "gueltig_ab")),
                    ("nettomiete_cent", lambda v: cent(v, "nettomiete")),
                    ("nebenkosten_cent", lambda v: cent(v, "nebenkosten"))):
        src = {"nettomiete_cent": "nettomiete", "nebenkosten_cent": "nebenkosten"}.get(key, key)
        raw = f.get(key) if f.get(key) not in (None, "") else f.get(src)
        try:
            out[key] = fn(raw) if not isinstance(raw, int) else raw
        except S.Invalid as e:
            errors.update(e.errors)
    if not out.get("gueltig_ab"):
        out["gueltig_ab"] = default_ab
    raw_tag = str(f.get("faellig_tag") or "").strip()
    if raw_tag:
        if not raw_tag.isdigit() or not 1 <= int(raw_tag) <= 31:
            errors["faellig_tag"] = "Tag 1 bis 31"
        else:
            out["faellig_tag"] = int(raw_tag)
    else:
        out["faellig_tag"] = None
    try:
        out["ust"] = _choice(f.get("ust"), S.JA_NEIN, "ust")
        out["anpassung"] = _choice(f.get("anpassung"), ANPASSUNG, "anpassung")
        out["status"] = _choice(f.get("status"), S.STATUS, "status")
    except S.Invalid as e:
        errors.update(e.errors)
    out["quelle"] = (f.get("quelle") or "").strip() or None
    if errors:
        raise S.Invalid(errors)
    return out


def _insert_bedingung(con, vid: int, b: dict, actor: str) -> int:
    clash = con.execute("SELECT id FROM vertragsbedingung WHERE vertrag_id=? AND storniert_am IS NULL AND "
                        "coalesce(gueltig_ab, '') = coalesce(?, '')", (vid, b["gueltig_ab"])).fetchone()
    if clash:
        raise S.Invalid({"gueltig_ab": "für diesen Tag gibt es schon Bedingungen; die alten erst stornieren"})
    bid = con.execute("INSERT INTO vertragsbedingung(vertrag_id, gueltig_ab, nettomiete_cent, nebenkosten_cent, ust, "
                      "faellig_tag, anpassung, quelle, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (vid, b["gueltig_ab"], b["nettomiete_cent"], b["nebenkosten_cent"], b["ust"], b["faellig_tag"],
                       b["anpassung"], b["quelle"], b["status"], DB.now_utc())).lastrowid
    audit.log(con, "bedingung", actor=actor, tbl="vertrag", row_id=vid, after={**b, "bedingung_id": bid})
    return bid


def add_bedingung(con, vid: int, f: dict, actor: str = audit.OWNER) -> int:
    if get(con, vid) is None:
        raise KeyError(vid)
    b = _clean_bedingung(f, default_ab=None)
    if not b["gueltig_ab"]:
        raise S.Invalid({"gueltig_ab": "Pflichtfeld"})
    with DB.tx(con):
        return _insert_bedingung(con, vid, b, actor)


def storno_bedingung(con, bid: int, grund: str, actor: str = audit.OWNER) -> None:
    if not grund.strip():
        raise S.Invalid({"grund": "bitte einen Grund angeben"})
    with DB.tx(con):
        r = con.execute("SELECT vertrag_id FROM vertragsbedingung WHERE id=? AND storniert_am IS NULL",
                        (bid,)).fetchone()
        if r is None:
            raise S.Invalid({"grund": "schon storniert oder unbekannt"})
        con.execute("UPDATE vertragsbedingung SET storniert_am=?, storno_grund=? WHERE id=?",
                    (DB.now_utc(), grund.strip(), bid))
        audit.log(con, "bedingung_storno", actor=actor, tbl="vertrag", row_id=r[0],
                  after={"bedingung_id": bid, "grund": grund.strip()})


def bedingungen(con, vid: int) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT * FROM vertragsbedingung WHERE vertrag_id=? ORDER BY coalesce(gueltig_ab, '') DESC, id DESC", (vid,))]


def bedingung_am(con, vid: int, tag: Optional[str] = None) -> Optional[dict]:
    tag = tag or date.today().isoformat()
    r = con.execute("SELECT * FROM vertragsbedingung WHERE vertrag_id=? AND storniert_am IS NULL AND "
                    "(gueltig_ab IS NULL OR gueltig_ab <= ?) ORDER BY coalesce(gueltig_ab, '') DESC, id DESC LIMIT 1",
                    (vid, tag)).fetchone()
    return dict(r) if r else None


BELEG_LABEL = {"beginn": "Beginn", "ende": "Ende der festen Laufzeit", "nettomiete_cent": "Nettomiete",
               "nebenkosten_cent": "Nebenkosten-Vorauszahlung", "ust": "Umsatzsteuer", "anpassung": "Mietanpassung"}


def belege(con, vid: int) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM vertrag_beleg WHERE vertrag_id=? ORDER BY id", (vid,)):
        d = dict(r)
        feld = d["feld"]
        if feld.startswith("stufe "):
            d["label"] = f"Mietstufe ab {feld[6:]}"
        else:
            d["label"] = BELEG_LABEL.get(feld, feld)
        money = feld.endswith("_cent") or feld.startswith("stufe ")
        d["anzeige"] = euro(int(d["wert"])) if money and (d["wert"] or "").isdigit() else d["wert"]
        out.append(d)
    return out


def einheiten_von(con, vid: int) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT e.*, o.kuerzel AS objekt_kuerzel FROM vertrag_einheit ve JOIN einheit e ON e.id=ve.einheit_id "
        "JOIN objekt o ON o.id=e.objekt_id WHERE ve.vertrag_id=? ORDER BY e.kuerzel", (vid,))]


def liste(con, tag: Optional[str] = None) -> list[dict]:
    tag = tag or date.today().isoformat()
    out = []
    for v in con.execute("SELECT v.*, p.name AS mieter, r.kuerzel AS vermieter FROM vertrag v "
                         "LEFT JOIN partei p ON p.id=v.mieter_id LEFT JOIN rechtstraeger r ON r.id=v.vermieter_id "
                         "WHERE v.archiviert_am IS NULL ORDER BY v.kuerzel"):
        d = dict(v)
        d["einheiten"] = ", ".join(e["kuerzel"] for e in einheiten_von(con, v["id"]))
        d["aktuell"] = bedingung_am(con, v["id"], tag)
        d["laeuft"] = (not v["beginn"] or v["beginn"] <= tag) and (not v["ende"] or tag <= v["ende"])
        out.append(d)
    return out


# ── review hints ───────────────────────────────────────────────────────────────────────────────────────────────────

def hinweise(con, tag: Optional[str] = None, ld_shas: Optional[dict] = None) -> list[S.Hinweis]:
    tag = tag or date.today().isoformat()
    out: list[S.Hinweis] = []
    for v in liste(con, tag):
        link = f"/vertraege/{v['id']}"
        k = v["kuerzel"]
        if v["art"] == "ohne_vertrag":
            out.append(S.Hinweis(f"{k}: Mietverhältnis ohne schriftlichen Vertrag", link))
        if not v["einheiten"]:
            out.append(S.Hinweis(f"{k}: keiner Einheit zugeordnet", link))
        if not v["mieter_id"]:
            out.append(S.Hinweis(f"{k}: kein Mieter zugeordnet", link))
        if v["laeuft"] and (v["aktuell"] is None or v["aktuell"]["nettomiete_cent"] is None):
            out.append(S.Hinweis(f"{k}: aktuelle Nettomiete unklar", link))
        if v["laeuft"] and v["aktuell"] is not None and v["aktuell"]["ust"] == "unklar":
            out.append(S.Hinweis(f"{k}: Umsatzsteuer auf die Miete unklar", link))
        if v["status"] == "unklar":
            out.append(S.Hinweis(f"{k}: Vertragsdaten noch nicht bestätigt", link, "info"))
        if ld_shas is not None and v["ld_doc_id"]:
            cur = ld_shas.get(v["ld_doc_id"])
            if cur is None:
                out.append(S.Hinweis(f"{k}: Dokument {v['ld_doc_id']} fehlt in lease-desk", link))
            elif cur != v["ld_sha256"]:
                out.append(S.Hinweis(f"{k}: Vertragsdatei {v['ld_doc_id']} hat sich seit der Übernahme geändert",
                                     link))
    rented = {r[0] for r in con.execute(
        "SELECT ve.einheit_id FROM vertrag_einheit ve JOIN vertrag v ON v.id=ve.vertrag_id "
        "WHERE v.archiviert_am IS NULL AND (v.beginn IS NULL OR v.beginn <= ?) AND (v.ende IS NULL OR ? <= v.ende)",
        (tag, tag))}
    for e in con.execute("SELECT id, kuerzel FROM einheit WHERE archiviert_am IS NULL ORDER BY kuerzel"):
        if e["id"] not in rented:
            out.append(S.Hinweis(f"{e['kuerzel']}: kein laufender Mietvertrag (Leerstand oder nicht erfasst)",
                                 f"/e/einheit/{e['id']}", "info"))
    return out


# ── taking a lease over from lease-desk ────────────────────────────────────────────────────────────────────────────

def match_partei(con, name: Optional[str]) -> Optional[int]:
    if not name:
        return None
    r = con.execute("SELECT id FROM partei WHERE archiviert_am IS NULL AND lower(name)=lower(?)",
                    (name.strip(),)).fetchone()
    return r[0] if r else None


def match_rechtstraeger(con, name: Optional[str]) -> Optional[int]:
    if not name:
        return None
    r = con.execute("SELECT id FROM rechtstraeger WHERE archiviert_am IS NULL AND lower(name)=lower(?)",
                    (name.strip(),)).fetchone()
    return r[0] if r else None


def bereits_uebernommen(con, doc_id: str) -> Optional[dict]:
    r = con.execute("SELECT id, kuerzel, ld_sha256 FROM vertrag WHERE ld_doc_id=? AND archiviert_am IS NULL",
                    (doc_id,)).fetchone()
    return dict(r) if r else None


def import_lease(con, doc: LD.Document, f: dict, einheit_ids, stufen_idx, actor: str = audit.OWNER) -> int:
    """Create the lease from the confirmed form. A value counts as taken over from lease-desk (and gets its quote
    stored) only when the confirmed value equals lease-desk's accepted value; anything else is the owner's input."""
    if bereits_uebernommen(con, doc.doc_id):
        raise S.Invalid({"kuerzel": f"Dokument {doc.doc_id} ist schon übernommen"})
    props = {v.feld: v for v in LD.vorschlaege(doc)}
    bed_form = {k: f.get(k, "") for k in ("nettomiete", "nebenkosten", "ust", "faellig_tag", "anpassung")}
    bed_form["gueltig_ab"] = f.get("beginn", "")
    bed_form["status"] = f.get("status", "unklar")
    bed_form["quelle"] = f"lease-desk {doc.doc_id}"
    bed = _clean_bedingung(bed_form, default_ab=None)
    vals = _clean_vertrag(con, f)

    confirmed = {"beginn": vals["beginn"], "ende": vals["ende"], "nettomiete_cent": bed["nettomiete_cent"],
                 "nebenkosten_cent": bed["nebenkosten_cent"], "ust": bed["ust"], "anpassung": bed["anpassung"]}
    belege = []
    for feld, wert in confirmed.items():
        p = props.get(feld)
        if p is not None and p.usable and p.wert == wert:
            supported = p.term.quote_supports_value
            belege.append({"feld": feld, "wert": str(wert), "zitat": p.term.quote if supported else "",
                           "seiten": ",".join(str(x) for x in p.term.pages) if supported else "",
                           "ld_doc_id": doc.doc_id, "ld_sha256": doc.sha256,
                           "ld_status": p.term.status if supported else "owner_corrected"})
    if not confirmed["beginn"]:
        bed["gueltig_ab"] = None
    all_st = LD.stufen(doc)
    chosen = []
    for raw in stufen_idx or []:
        if not str(raw).isdigit() or int(raw) >= len(all_st) or not all_st[int(raw)].usable:
            raise S.Invalid({"stufen": "unbekannte oder nicht übernehmbare Stufe"})
        s = all_st[int(raw)]
        chosen.append({"gueltig_ab": s.ab, "nettomiete_cent": s.nettomiete_cent if s.nettomiete_cent is not None
                       else bed["nettomiete_cent"], "nebenkosten_cent": s.nebenkosten_cent
                       if s.nebenkosten_cent is not None else bed["nebenkosten_cent"], "ust": bed["ust"],
                       "faellig_tag": bed["faellig_tag"], "anpassung": bed["anpassung"],
                       "quelle": f"lease-desk {s.herkunft}", "status": bed["status"]})
        belege.append({"feld": f"stufe {s.ab}", "wert": str(s.nettomiete_cent), "zitat": s.term.quote,
                       "seiten": ",".join(str(x) for x in s.term.pages), "ld_doc_id": s.doc_id,
                       "ld_sha256": doc.sha256 if s.doc_id == doc.doc_id else _sha_of(doc, s.doc_id),
                       "ld_status": s.term.status})
    return create(con, f, einheit_ids, bedingung=None, belege=belege,
                  stufen=[bed] + chosen, ld=(doc.doc_id, doc.sha256), actor=actor)


def _sha_of(doc: LD.Document, doc_id: str) -> str:
    return next((a.sha256 for a in doc.amendments if a.doc_id == doc_id), "")
