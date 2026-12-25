"""The docs follow docs/CLAUDE.md: every page has its header, is in the index, and every link resolves. Pages are linked
as [[page]]; the public export turns that into Markdown links, so both forms count."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

DOCS = Path(__file__).resolve().parents[1] / "docs"
PAGES = sorted((DOCS / "pages").rglob("*.md"))
LINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
MD_LINK = re.compile(r"\]\(([^)#:\s]+\.md)(?:#[^)]*)?\)")


def _kopf(p: Path) -> dict:
    text = p.read_text(encoding="utf-8")
    assert text.startswith("---\n"), p
    return yaml.safe_load(text.split("---\n", 2)[1])


def test_every_page_has_its_header():
    assert PAGES
    for p in PAGES:
        k = _kopf(p)
        assert {"title", "type", "status", "updated", "code"} <= set(k), p
        assert k["type"] in ("system", "funktion", "referenz"), p
        assert k["status"] in ("stabil", "entwurf", "zu-pruefen"), p
        assert p.parent.name == {"system": "system", "funktion": "funktionen", "referenz": "referenz"}[k["type"]], p
        for c in k["code"] or []:
            assert (DOCS.parent / c.split("#")[0].split("::")[0]).exists(), (p.name, c)


def test_file_names_are_unique_and_plain():
    names = [p.stem for p in PAGES]
    assert len(names) == len(set(names))
    assert all(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", n) for n in names), names


def test_every_link_resolves_and_every_page_is_in_the_index():
    names = {p.stem for p in PAGES}
    for f in PAGES + [DOCS / "index.md", DOCS / "log.md", DOCS / "backlog.md"]:
        for target in LINK.findall(f.read_text(encoding="utf-8")):
            assert target.strip() in names | {"backlog", "index", "log"}, (f.name, target)
        for target in MD_LINK.findall(f.read_text(encoding="utf-8")):
            assert (f.parent / target).exists(), (f.name, target)
    text = (DOCS / "index.md").read_text(encoding="utf-8")
    index = set(LINK.findall(text)) | {Path(t).stem for t in MD_LINK.findall(text)}
    assert names <= index, names - index


def test_log_entries_have_the_parseable_prefix():
    heads = [ln for ln in (DOCS / "log.md").read_text(encoding="utf-8").splitlines() if ln.startswith("## ")]
    assert heads and all(re.match(r"## \[\d{4}-\d{2}-\d{2}\] (meilenstein|entscheidung|doku|korrektur) \| ", h)
                         for h in heads), heads
