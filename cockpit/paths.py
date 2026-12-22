"""Where the data lives, and the rule that keeps real data out of every git repository.

The data folder is named by `COCKPIT_DATA_DIR`. There is deliberately no default: a default such as `./data` would
sit inside the repository. Every command that touches data checks, each time it runs, that the folder is not inside
a git working tree and that it carries the marker file written by `init-data`.

The marker says what kind of folder it is:

- "real": real data. The database must be encrypted (SQLCipher); its key lives in the secret store.
- "demo": invented data only. The database is plain SQLite. Code that must only run on one kind checks `lay.kind`
  (sample data refuses a real folder; mail and bank use their invented stand-ins only in a demo folder).
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DATA_ENV = "COCKPIT_DATA_DIR"
MARKER = "cockpit-data.json"
KINDS = ("real", "demo")

PKG_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = PKG_DIR / "templates"
STATIC_DIR = PKG_DIR / "static"
SAMPLES_DIR = PKG_DIR / "samples"


class DataDirError(RuntimeError):
    """The data folder is missing, misplaced or of the wrong kind."""


def inside_git_repo(path: Path) -> Optional[Path]:
    """The root of the git working tree that contains `path`, or None. Checks the folder and every parent."""
    path = Path(path).resolve()
    for parent in (path, *path.parents):
        if (parent / ".git").exists():
            return parent
    return None


@dataclass(frozen=True)
class Layout:
    root: Path
    kind: str
    data_id: str

    @property
    def db(self) -> Path:
        return self.root / "cockpit.db"

    @property
    def auth(self) -> Path:
        return self.root / "auth.json"

    @property
    def documents(self) -> Path:
        return self.root / "dokumente"

    @property
    def tmp(self) -> Path:
        return self.root / "tmp"

    @property
    def marker(self) -> Path:
        return self.root / MARKER

    @property
    def encrypted(self) -> bool:
        return self.kind == "real"

    def ensure_dirs(self) -> None:
        for d in (self.documents, self.tmp):
            d.mkdir(parents=True, exist_ok=True)


def _refuse_repo(root: Path) -> None:
    repo = inside_git_repo(root)
    if repo is not None:
        raise DataDirError(f"the data folder lies inside the git repository {repo}; choose a folder outside every repo")


def read_marker(root: Path) -> Optional[dict]:
    try:
        rec = json.loads((Path(root) / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if rec.get("kind") not in KINDS or not rec.get("data_id"):
        return None
    return rec


def init_data_dir(root: Path, kind: str) -> Layout:
    """Create a new data folder. Refuses a folder inside a repo, and an existing folder that is not empty."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    root = Path(root).resolve()
    _refuse_repo(root)
    if root.exists() and any(root.iterdir()):
        raise DataDirError(f"{root} is not empty; init-data only creates new data folders")
    root.mkdir(parents=True, exist_ok=True)
    rec = {"format": 1, "kind": kind, "data_id": secrets.token_hex(8),
           "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (root / MARKER).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    lay = Layout(root, kind, rec["data_id"])
    lay.ensure_dirs()
    return lay


def layout_of(root: Path, expect_kind: Optional[str] = None) -> Layout:
    """The layout of an existing data folder, after the repo check and the marker check."""
    root = Path(root).resolve()
    _refuse_repo(root)
    rec = read_marker(root)
    if rec is None:
        raise DataDirError(f"{root} is not a cockpit data folder (no valid {MARKER}); run init-data first")
    if expect_kind and rec["kind"] != expect_kind:
        raise DataDirError(f"{root} holds {rec['kind']} data, this command needs {expect_kind} data")
    lay = Layout(root, rec["kind"], rec["data_id"])
    lay.ensure_dirs()
    return lay


def current(expect_kind: Optional[str] = None) -> Layout:
    """The data folder named by COCKPIT_DATA_DIR, checked."""
    raw = os.environ.get(DATA_ENV)
    if not raw:
        raise DataDirError(f"{DATA_ENV} is not set; point it at the data folder (outside every git repository)")
    return layout_of(Path(raw), expect_kind)
