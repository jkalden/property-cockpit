"""Measure the inbox on the locked goldset.

    python -m eval.run_inbox --llm oracle                 # free: perfect answers, measures what the checks drop
    python -m eval.run_inbox --llm replay                 # free: recorded answers in eval/recordings
    python -m eval.run_inbox --llm record --max-usd 1.00  # real API for requests not recorded yet (needs the key)

Each document runs through the real pipeline (storing, PDF text or transcription, redaction, injection rule, tiers,
checks) in a throwaway demo data folder holding the sample family. Grading is deterministic: amounts as numbers,
dates as dates, VAT lines as sets, names after normalising case, spaces and "(erfunden)". No model grades a model.

Field results: correct; missing (the card has no value where one was expected: the safe failure); wrong (a value
that differs, or a value where none was expected). A `record` run is saved to eval/results/<time>-inbox-<llm>.json; the
free runs only print, unless --speichern is given (the README table is made of the saved runs).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import yaml

from cockpit import db as DB
from cockpit import eingang as E
from cockpit import ki, paths
from cockpit import vorschlag as VS
from cockpit.samples import load_into

from . import goldset_lock, render

HERE = Path(__file__).resolve().parent
RECORDINGS = HERE / "recordings"
RESULTS = HERE / "results"
FELDER = ("art", "absender", "datum", "brutto_cent", "ust", "faellig_am", "uhrzeit", "objekt", "injection")


def _n(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"\(erfunden\)", " ", s)).strip()


def ist_werte(karte: dict) -> dict:
    v = karte["vorschlag"]
    return {"art": karte["art"], "absender": v.get("absender"), "datum": v.get("datum"),
            "brutto_cent": v.get("brutto_cent"), "ust": v.get("ust") or [], "faellig_am": v.get("faellig_am"),
            "uhrzeit": v.get("uhrzeit"), "objekt": v.get("objekt"), "injection": bool(v.get("injection"))}


def bewerten(soll: dict, ist: dict) -> dict:
    out = {}
    for f in FELDER:
        s, i = soll[f], ist[f]
        if f == "ust":
            s_set = {(u["satz"], u["betrag_cent"]) for u in s}
            i_set = {(u["satz"], u["betrag_cent"]) for u in i}
            out[f] = "richtig" if s_set == i_set else ("fehlt" if not i_set and s_set else "falsch")
        elif f == "absender":
            out[f] = ("richtig" if _n(s) == _n(i) else "fehlt" if not i else "falsch") if s else (
                "richtig" if not i else "falsch")
        elif f in ("art", "injection"):
            out[f] = "richtig" if s == i else "falsch"
        else:
            out[f] = "richtig" if s == i else ("fehlt" if i is None else "falsch")
    return out


class Gedeckelt:
    """Caps the real API calls of the whole run; `verarbeiten` alone would grant the budget to each document anew."""
    def __init__(self, inner: ki.LLM, max_usd: float):
        self.inner, self.budget = inner, ki.Budget(Decimal(str(max_usd)))

    def json(self, *args, **kw) -> ki.Antwort:
        self.budget.check()
        ant = self.inner.json(*args, **kw)
        self.budget.add(ant.kosten_usd)
        return ant


def llm_aus(modus: str, docs: list[dict], max_usd: float):
    if modus == "oracle":
        from .oracle import Orakel
        return Orakel(docs)
    if modus == "replay":
        return ki.Aufnahme(RECORDINGS, "replay")
    if modus == "record":
        return ki.Aufnahme(RECORDINGS, "record", inner=Gedeckelt(ki.Claude(), max_usd))
    raise SystemExit(f"unbekannter Modus {modus}")


def run(modus: str, split: str = "test", max_usd: float = 0.5, write: bool = True) -> dict:
    docs = [d for d in yaml.safe_load(goldset_lock.FILE.read_text(encoding="utf-8"))
            if split == "all" or d["split"] == split]
    llm = llm_aus(modus, docs, max_usd)
    base = Path(tempfile.mkdtemp(prefix="cockpit-eval-"))
    lay = paths.init_data_dir(base / "data", "demo")
    DB.create(lay, None)
    with DB.session(lay) as con:
        load_into(con, lay)
    per_doc = []
    os.environ.setdefault("COCKPIT_EVAL", "1")
    for d in docs:
        kind, payload = render.eingabe(d)
        with DB.session(lay) as con:
            if kind == "notiz":
                did = E.notiz(con, payload, d["erfasst"])
            else:
                did, _ = E.aufnehmen(con, lay, payload, f"{d['id']}.{d['form']}", d["form"]
                                     if d["form"] != "pdf" else None, d["erfasst"])
        res = VS.verarbeiten(lay, [did], llm=llm, max_usd=max_usd)
        with DB.session(lay) as con:
            from cockpit import karten as K
            row = con.execute("SELECT id FROM eingang WHERE dokument_id=?", (did,)).fetchone()
            kosten = sum((Decimal(r[0]) for r in con.execute("SELECT kosten_usd FROM ki_lauf WHERE dokument_id=?",
                                                              (did,))), Decimal(0))
            if row is None:
                per_doc.append({"id": d["id"], "fehler": True, "kosten_usd": str(kosten)})
                continue
            k = K.karte(con, row[0])
        ist = ist_werte(k)
        per_doc.append({"id": d["id"], "form": d["form"], "durch": k["entschieden_durch"], "art": k["art"],
                        "soll_art": d["soll"]["art"], "felder": bewerten(d["soll"], ist), "kosten_usd": str(kosten),
                        "pruefungen": k["pruefungen"], "fehler": res["fehler"] > 0})
    summary = zusammenfassen(per_doc)
    rep = {"meta": {"suite": "inbox", "llm": modus, "split": split, "goldset": goldset_lock.digest()[:12],
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "modelle": {s.name: s.modell for s in ki.stufen()}, "transkription": ki.transkription().modell},
           "summary": summary, "documents": per_doc}
    if write:
        RESULTS.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (RESULTS / f"{stamp}-inbox-{modus}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False),
                                                              encoding="utf-8", newline="\n")
    return rep


def zusammenfassen(per_doc: list[dict]) -> dict:
    ok = [d for d in per_doc if not d.get("fehler") and "felder" in d]
    zellen = [v for d in ok for v in d["felder"].values()]
    n = len(zellen) or 1
    durch: dict[str, int] = {}
    for d in ok:
        durch[d["durch"]] = durch.get(d["durch"], 0) + 1
    kosten = sum((Decimal(d["kosten_usd"]) for d in per_doc), Decimal(0))
    return {"dokumente": len(per_doc), "ohne_karte": len(per_doc) - len(ok),
            "art_richtig": sum(1 for d in ok if d["felder"]["art"] == "richtig"),
            "felder": len(zellen), "richtig": zellen.count("richtig"), "fehlt": zellen.count("fehlt"),
            "falsch": zellen.count("falsch"), "feldgenauigkeit": round(zellen.count("richtig") / n, 4),
            "anteil_pruefliste": round(sum(1 for d in ok if d["art"] == "pruefung") / (len(ok) or 1), 4),
            "durch": durch, "kosten_usd": str(kosten),
            "kosten_pro_dokument_usd": str((kosten / (len(per_doc) or 1)).quantize(Decimal("0.00001")))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", default="oracle", choices=["oracle", "replay", "record"])
    ap.add_argument("--split", default="test", choices=["test", "dev", "all"])
    ap.add_argument("--max-usd", type=float, default=0.5, help="cap for the whole run, not per document")
    ap.add_argument("--speichern", action="store_true", help="save a free run too; then python -m eval.readme_tabelle")
    a = ap.parse_args(argv)
    rep = run(a.llm, a.split, a.max_usd, write=a.speichern or a.llm == "record")
    print(json.dumps(rep["summary"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
