"""The invented sample family: test data from milestone 0 on, and the data of the public demo.

Nothing in it is real. Places carry postcodes starting with 00 (none exist in Germany), mail addresses end in
.example, and names, shares, trades and amounts are chosen not to resemble any real family office.

`load_into` writes it into a DEMO data folder only; it refuses a database that holds real data.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from ..paths import SAMPLES_DIR


def load_family(path: Path | None = None) -> dict:
    with open(path or SAMPLES_DIR / "familie.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_into(con, lay, family: dict | None = None) -> dict:
    """Load the family into an empty demo database. Returns {kuerzel: id}."""
    from .. import stammdaten as S
    if lay.kind != "demo":
        raise RuntimeError("sample data goes into demo data folders only")
    if con.execute("SELECT count(*) FROM rechtstraeger").fetchone()[0]:
        raise RuntimeError("the database already holds master data")
    fam = family or load_family()
    ids: dict[str, int] = {}
    for p in fam["personen"]:
        ids[p["id"]] = S.create(con, "rechtstraeger", {"kuerzel": p["id"], "name": p["name"], "art": "person",
                                                       "status": "bestaetigt", "notiz": p.get("rolle", "")})
    for r in fam["rechtstraeger"]:
        ids[r["id"]] = S.create(con, "rechtstraeger", {"kuerzel": r["id"], "name": r["name"],
                                                       "art": r["art"].lower(), "status": "bestaetigt"})
    for r in fam["rechtstraeger"]:
        for g in r["gesellschafter"]:
            S.add_beteiligung(con, ids[g["halter"]], f"rt:{ids[r['id']]}", str(g["quote"]),
                              g.get("ab", ""), "Gesellschaftsvertrag (erfunden)", "bestaetigt")
    for st in fam.get("steuerkonten", []):
        S.create(con, "steuerkonto", {"rechtstraeger_id": str(ids[st["rechtstraeger"]]),
                                      "finanzamt": st.get("finanzamt", ""), "steuerarten": st.get("steuerarten", ""),
                                      "ust_zeitraum": st.get("ust_zeitraum", "unklar"),
                                      "dauerfrist": st.get("dauerfrist", "unklar"),
                                      "versteuerung": st.get("versteuerung", "unklar"), "status": "unklar"})
    for o in fam["objekte"]:
        strasse, ort = (s.strip() for s in o["anschrift"].split(",", 1))
        plz, stadt = ort.split(" ", 1)
        ids[o["id"]] = S.create(con, "objekt", {"kuerzel": o["id"], "name": o["name"], "strasse": strasse,
                                                "plz": plz, "ort": stadt, "status": "bestaetigt"})
        S.add_beteiligung(con, ids[o["eigentuemer"]], f"obj:{ids[o['id']]}", "100", "", "Grundbuch (erfunden)",
                          "bestaetigt")
        for e in o["einheiten"]:
            eid = S.create(con, "einheit", {"objekt_id": str(ids[o["id"]]), "kuerzel": e["id"],
                                            "bezeichnung": e["nutzung"], "art": e["art"].lower(),
                                            "flaeche_m2": str(e["flaeche_m2"]), "status": "bestaetigt"})
            if "ust_option" in e:
                S.set_ust(con, eid, "ja" if e["ust_option"] else "nein", "", "Mietvertrag (erfunden)")
    for p in fam["parteien"]:
        S.create(con, "partei", {"art": p.get("art", "mieter"), "name": p["name"], "kontakt": p.get("mail", ""),
                                 "absender": p.get("mail", "")})
    for k in fam.get("konten", []):
        ids["konto:" + k["bezeichnung"]] = S.create(con, "konto", {
            "inhaber_id": str(ids[k["inhaber"]]), "bezeichnung": k["bezeichnung"], "bank": k.get("bank", ""),
            "iban": k.get("iban", ""), "zugriff": k.get("zugriff", "unklar")})
    parteien = {p["id"]: p["name"] for p in fam["parteien"]}
    for v in fam.get("vertraege", []):
        from .. import vertraege as V
        mieter = con.execute("SELECT id FROM partei WHERE name=?", (parteien[v["mieter"]],)).fetchone()[0]
        einheiten = [str(con.execute("SELECT id FROM einheit WHERE kuerzel=?", (e,)).fetchone()[0])
                     for e in v["einheiten"]]
        ids["vertrag:" + v["kuerzel"]] = V.create(
            con, {"kuerzel": v["kuerzel"], "mieter_id": str(mieter), "vermieter_id": str(ids[v["vermieter"]]),
                  "konto_id": str(ids["konto:" + v["konto"]]), "beginn": v["beginn"], "art": "schriftlich",
                  "status": "bestaetigt"}, einheiten,
            bedingung={"nettomiete": v["nettomiete"], "nebenkosten": v["nebenkosten"], "ust": v["ust"],
                       "faellig_tag": str(v["faellig_tag"]), "anpassung": v["anpassung"], "status": "bestaetigt",
                       "quelle": "Mietvertrag (erfunden)"})
    from .. import objektwerte as W
    for w in fam.get("wertansaetze", []):
        W.wertansatz_neu(con, {"objekt_id": str(ids[w["objekt"]]), "stichtag": w["stichtag"], "wert": w["wert"],
                               "methode": w["methode"], "quelle": w["quelle"]})
    for m in fam.get("massnahmen", []):
        einheit = con.execute("SELECT id FROM einheit WHERE kuerzel=?", (m["einheit"],)).fetchone()[0] \
            if m.get("einheit") else ""
        W.massnahme_neu(con, {"objekt_id": str(ids[m["objekt"]]), "einheit_id": str(einheit), "titel": m["titel"],
                              "art": m["art"], "status": m["status"], "geplant_fuer": m.get("geplant_fuer", ""),
                              "kosten_plan": m.get("kosten_plan", ""),
                              "kosten_plan_quelle": m.get("kosten_plan_quelle", "")})
    from .. import markt as MK
    for p in fam.get("marktpunkte", []):
        MK.erfassen(con, {"quelle": "beispiel", "titel": p["titel"], "stichtag": p["stichtag"],
                          "wert": p.get("wert", ""), "spanne_von": p.get("spanne_von", ""),
                          "spanne_bis": p.get("spanne_bis", ""), "einheit": p["einheit"],
                          "objekt_id": str(ids[p["objekt"]]) if p.get("objekt") else "",
                          "fundstelle": "familie.yaml (erfunden)"}, demo=True)
    for v in fam.get("vorgaenge", []):
        S.create(con, "vorgang", {"titel": v["titel"], "beschreibung": v.get("beschreibung", ""),
                                  "objekt_id": str(ids[v["objekt"]]) if v.get("objekt") else "", "status": "offen"})
    for pp in fam.get("pruefpunkte", []):
        S.create(con, "pruefpunkt", {"kuerzel": pp["kuerzel"], "frage": pp["frage"],
                                     "blockiert": pp.get("blockiert", "")})
    return ids
