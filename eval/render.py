"""Turn the goldset's texts into the inputs the inbox gets: phone photos (tilted, grey, noisy PNG), scans (straight,
grey PNG), PDFs with a text layer, and notes (plain text). Deterministic: the same goldset gives the same bytes."""
from __future__ import annotations

import io
import random
from datetime import datetime, timezone

from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _latin1(s: str) -> str:
    return s.replace("–", "-").replace("„", '"').replace("“", '"').encode("latin-1", "replace").decode("latin-1")


def bild(text: str, seed: int, foto: bool) -> bytes:
    rnd = random.Random(seed)
    try:
        font = ImageFont.load_default(size=26)
    except TypeError:                                     # older Pillow without scalable default font
        font = ImageFont.load_default()
    lines = text.rstrip("\n").splitlines()
    w, h = 1100, 120 + 40 * len(lines)
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((50, 50 + 40 * i), ln, fill=20, font=font)
    if foto:
        img = img.rotate(rnd.uniform(-2.5, 2.5), expand=True, fillcolor=235)
        d = ImageDraw.Draw(img)
        for _ in range(4000):                             # seeded speckles: Image.effect_noise cannot be seeded
            x, y = rnd.randrange(img.width), rnd.randrange(img.height)
            d.point((x, y), fill=rnd.randrange(120, 230))
        img = img.filter(ImageFilter.GaussianBlur(0.6))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def pdf(text: str) -> bytes:
    from fpdf import FPDF
    p = FPDF(format="A4")
    p.set_compression(False)
    p.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))      # same bytes on every run
    p.add_page()
    p.set_font("Helvetica", size=10)
    for ln in text.rstrip("\n").splitlines():
        p.cell(0, 6, _latin1(ln), new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())


def eingabe(doc: dict) -> tuple[str, bytes | str]:
    """("notiz", text) or ("datei", bytes)."""
    seed = int(doc["id"][1:])
    if doc["form"] == "notiz":
        return "notiz", doc["text"].strip()
    if doc["form"] == "pdf":
        return "datei", pdf(doc["text"])
    return "datei", bild(doc["text"], seed, foto=doc["form"] == "foto")
