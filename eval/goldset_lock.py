"""Lock the goldset: write the SHA-256 of eval/goldset/dokumente.yaml to GOLDSET.lock.

Run once, before any processing code exists, and commit both files together. tests/test_goldset.py fails when the
goldset changes without a new lock, so a later "fix" of an expected value cannot slip in unnoticed. A deliberate
change needs a new lock and a commit that says why.

    python -m eval.goldset_lock
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

GOLD = Path(__file__).resolve().parent / "goldset"
FILE = GOLD / "dokumente.yaml"
LOCK = GOLD / "GOLDSET.lock"


def digest() -> str:
    return hashlib.sha256(FILE.read_bytes()).hexdigest()


def main() -> int:
    docs = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    rec = {"file": FILE.name, "sha256": digest(), "documents": len(docs),
           "test": sum(1 for d in docs if d["split"] == "test"), "dev": sum(1 for d in docs if d["split"] == "dev"),
           "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    LOCK.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(rec, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
