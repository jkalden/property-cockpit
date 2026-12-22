"""The README's results table is the one the result files give, and the personal-data scan keeps working."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from eval import readme_tabelle as RT

ROOT = Path(__file__).resolve().parent.parent


def test_the_readme_table_matches_the_result_files():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert RT.block() in text, "python -m eval.readme_tabelle ausführen"
    assert len(RT.laeufe()) >= 1


def _pii():
    spec = importlib.util.spec_from_file_location("check_pii", ROOT / "scripts" / "check_pii.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_pii"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_scan_finds_what_it_should_and_spares_references(tmp_path):
    pii = _pii()
    # assembled at run time, so the repository's own guard tests do not see a real-looking address or IBAN
    adresse = "someone" + "@" + "gmail" + ".com"
    iban = " ".join(["DE89", "3704", "0044", "0532", "0130", "00"])      # the well-known example IBAN
    telefon = "0151" + " " + "2345678"
    kinds = {f.kind for f in pii.scan_text(f"mail an {adresse}, Tel. {telefon}, {iban}")}
    assert kinds == {"email", "phone", "iban"}
    assert pii.scan_text("post@speichenwerk.example, Az. S 7344/00040/008/034, XX66 0000 0000 0000 0066") == []
    funde = pii.scan_text("Familie Musterfrau", denylist=["musterfrau"])
    assert [str(f) for f in funde] == ["<text>:1: denylist: entry #1"]          # never prints the entry itself
    inside = ROOT / "deny.txt"
    import pytest
    with pytest.raises(SystemExit, match="inside the repository"):
        pii.load_denylist(ROOT, {pii.DENYLIST_ENV: str(inside)})
    outside = tmp_path / "deny.txt"
    outside.write_text("# Kommentar\nMusterfrau\n\n", encoding="utf-8")
    assert pii.load_denylist(ROOT, {pii.DENYLIST_ENV: str(outside)}) == ["Musterfrau"]
