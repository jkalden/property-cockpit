"""Write the results table of the inbox measurement into README.md, between the two markers, from the result files
in eval/results/ (PLAN M6: the table is generated from the runs; tests/test_readme.py fails when they differ).

    python -m eval.readme_tabelle            rewrite the block in README.md
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
START, ENDE = "<!-- eval:start -->", "<!-- eval:end -->"
MODUS = {"oracle": "oracle (perfect answers; measures the code's checks, not a model)",
         "replay": "replay (recorded model answers)", "record": "record (live Anthropic API)"}

DURCH = {"pruefung": "review list", "regel": "rule"}


def laeufe() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "eval" / "results").glob("*-inbox-*.json"))]


def tabelle() -> str:
    zeilen = ["| Run | Documents | Fields right / missing / wrong | Field accuracy | To review | Decided by | Cost per document |",
              "|---|---|---|---|---|---|---|"]
    for lauf in laeufe():
        m, s = lauf["meta"], lauf["summary"]
        durch = ", ".join(f"{DURCH.get(k, k)} {v}" for k, v in sorted(s["durch"].items()))
        zeilen.append(f"| {m['created_at'][:10]} {MODUS.get(m['llm'], m['llm'])}, split {m['split']}, goldset "
                      f"{m['goldset']} | {s['dokumente']} | {s['richtig']} / {s['fehlt']} / {s['falsch']} of "
                      f"{s['felder']} | {s['feldgenauigkeit']:.1%} | {s['anteil_pruefliste']:.0%} | {durch} | "
                      f"{s['kosten_pro_dokument_usd']} USD |")
    return "\n".join(zeilen)


def block() -> str:
    return f"{START}\n{tabelle()}\n{ENDE}"


def main() -> int:
    text = README.read_text(encoding="utf-8")
    a, b = text.index(START), text.index(ENDE) + len(ENDE)
    README.write_text(text[:a] + block() + text[b:], encoding="utf-8", newline="\n")
    print("README.md: table rewritten from", len(laeufe()), "run(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
