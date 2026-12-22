"""A model stand-in that answers every goldset document perfectly: it quotes the expected values exactly as they
stand in the document. Run through the real pipeline, it shows what the checks themselves cost: every value the
oracle gives that does not arrive in the card was dropped by code, not by a model."""
from __future__ import annotations

import base64
import hashlib
import re
from decimal import Decimal

from cockpit import ki

from . import render


def _de(c: int) -> str:
    s = f"{abs(c) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if c < 0 else "") + s


def _find_date(iso: str, text: str) -> str | None:
    y, m, d = iso.split("-")
    for cand in (f"{d}.{m}.{y}", f"{int(d)}.{int(m)}.{y}", f"{d}.{m}.{y[2:]}", f"{d}.{m}."):
        if cand in text:
            return cand
    return None


def _find_time(hhmm: str, text: str) -> str | None:
    h, mi = hhmm.split(":")
    for cand in (f"{h}:{mi}", f"{int(h)}:{mi}", f"{int(h)} Uhr", f"{h} Uhr"):
        if cand in text:
            return cand
    return None


class Orakel:
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.bilder = {}
        for d in docs:
            if d["form"] in ("foto", "scan"):
                data = render.bild(d["text"], int(d["id"][1:]), foto=d["form"] == "foto")
                self.bilder[hashlib.sha256(_png_normalized(data)).hexdigest()] = d

    def _doc_for_text(self, prompt: str) -> dict:
        """The goldset document most of whose lines appear in the prompt (several share a first line)."""
        def n(s):
            return re.sub(r"\s+", " ", s).strip().lower()
        flat = n(prompt)
        best, score = None, 0
        for d in self.docs:
            lines = [n(x) for x in d["text"].splitlines() if x.strip()]
            s = sum(1 for x in lines if x in flat) / len(lines)
            if s > score:
                best, score = d, s
        if best is None or score < 0.5:
            raise KeyError("unbekanntes Dokument")
        return best

    def json(self, stufe, system, content, schema, max_tokens=4000):
        block = content[0]
        if block["type"] in ("image", "document"):
            raw = base64.standard_b64decode(block["source"]["data"])
            d = self.bilder.get(hashlib.sha256(raw).hexdigest())
            if d is None:
                return ki.Antwort(None, "orakel", "end_turn", fehler="unbekanntes Bild")
            return ki.Antwort({"text": d["text"]}, "orakel", "end_turn", 10, 10, Decimal(0))
        text = block["text"]
        d = self._doc_for_text(text)
        s = d["soll"]
        doc_text = text.split("<dokument>", 1)[1]
        ans = {"art": s["art"], "titel": "Vorgang", "absender": s["absender"],
               "datum_text": _find_date(s["datum"], doc_text) if s["datum"] else None,
               "brutto_text": _de(s["brutto_cent"]) if s["brutto_cent"] is not None else None,
               "ust": [{"satz": u["satz"], "betrag_text": _de(u["betrag_cent"])} for u in s["ust"]],
               "faellig_text": _find_date(s["faellig_am"], doc_text) if s["faellig_am"] else None,
               "uhrzeit_text": _find_time(s["uhrzeit"], doc_text) if s["uhrzeit"] else None,
               "objekt": s["objekt"], "sicher": s["art"] != "pruefung", "begruendung": "Orakel"}
        return ki.Antwort(ans, "orakel", "end_turn", 10, 10, Decimal(0))


def _png_normalized(data: bytes) -> bytes:
    from cockpit.eingang import foto_normalisieren
    return foto_normalisieren(data)
