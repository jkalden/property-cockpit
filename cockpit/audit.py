"""The audit log (`protokoll`): who did what, when, with the values before and after.

Append-only in the database itself (triggers refuse UPDATE and DELETE). Entries hold ids, counts, dates and amounts,
never document text and never a secret.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from . import db as DB

OWNER = "owner"
SYSTEM = "system"


def _j(v: Any) -> Optional[str]:
    return None if v is None else json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def log(con, action: str, *, actor: str = SYSTEM, tbl: Optional[str] = None, row_id: Optional[int] = None,
        before: Any = None, after: Any = None, note: Optional[str] = None) -> int:
    """Append one entry. Runs in the caller's transaction if there is one, else in its own."""
    sql = ("INSERT INTO protokoll(at, actor, action, tbl, row_id, before_json, after_json, note) "
           "VALUES (?,?,?,?,?,?,?,?)")
    args = (DB.now_utc(), actor, action, tbl, row_id, _j(before), _j(after), note)
    if con.in_transaction:
        return con.execute(sql, args).lastrowid
    with DB.tx(con):
        return con.execute(sql, args).lastrowid


def recent(con, n: int = 20) -> list[dict]:
    rows = con.execute("SELECT id, at, actor, action, tbl, row_id, note FROM protokoll ORDER BY id DESC LIMIT ?",
                       (n,)).fetchall()
    return [dict(r) for r in rows]


def last(con, action: str) -> Optional[dict]:
    r = con.execute("SELECT id, at, actor, action, note FROM protokoll WHERE action=? ORDER BY id DESC LIMIT 1",
                    (action,)).fetchone()
    return dict(r) if r else None
