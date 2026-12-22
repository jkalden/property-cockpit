"""Real data is encrypted at rest; the audit log cannot be changed."""
from __future__ import annotations

import pytest

from cockpit import audit, paths, secretstore
from cockpit import db as DB


def test_real_database_is_encrypted(real):
    assert DB.is_encrypted(real.db)
    with DB.session(real) as con:
        audit.log(con, "probe", note="Hafenkante Klartextprobe")
        assert con.execute("PRAGMA cipher_version").fetchone()[0]
    raw = real.db.read_bytes() + (real.db.with_name("cockpit.db-wal").read_bytes()
                                  if real.db.with_name("cockpit.db-wal").exists() else b"")
    assert b"Klartextprobe" not in raw
    assert b"protokoll" not in raw                         # not even the schema is readable


def test_wrong_key_is_refused(real):
    with pytest.raises(DB.DatabaseError, match="wrong key"):
        DB.connect(real.db, DB.new_key())


def test_plain_sqlite_cannot_read_real_data(real):
    with pytest.raises(DB.DatabaseError):
        DB.connect(real.db, None)


def test_missing_key_is_a_clear_error(real, keyring_store):
    keyring_store.clear()
    with pytest.raises(DB.DatabaseError, match="no database key"):
        DB.key_for(real)


def test_key_format_is_checked(real):
    with pytest.raises(DB.DatabaseError, match="wrong format"):
        DB.connect(real.db, "x'; DROP TABLE protokoll; --")


def test_demo_database_is_plain(demo):
    assert not DB.is_encrypted(demo.db)


def test_keys_are_per_data_folder(tmp_path, keyring_store):
    a = paths.init_data_dir(tmp_path / "a", "real")
    b = paths.init_data_dir(tmp_path / "b", "real")
    secretstore.put(secretstore.DB_KEY, DB.new_key(), scope=a.data_id)
    secretstore.put(secretstore.DB_KEY, DB.new_key(), scope=b.data_id)
    assert DB.key_for(a) != DB.key_for(b)
    assert len([k for k in keyring_store if k[1].startswith("db_key-")]) == 2


def test_protokoll_is_append_only(real):
    with DB.session(real) as con:
        rid = audit.log(con, "probe", after={"betrag_cent": 12345})
        with pytest.raises(Exception, match="append-only"):
            with DB.tx(con):
                con.execute("UPDATE protokoll SET note='changed' WHERE id=?", (rid,))
        with pytest.raises(Exception, match="append-only"):
            with DB.tx(con):
                con.execute("DELETE FROM protokoll WHERE id=?", (rid,))
        assert audit.recent(con, 1)[0]["action"] == "probe"


def test_migrations_are_idempotent(real):
    with DB.session(real) as con:
        v1 = DB.migrate(con)
        v2 = DB.migrate(con)
        assert v1 == v2 == con.execute("PRAGMA user_version").fetchone()[0] == len(DB.MIGRATIONS)
