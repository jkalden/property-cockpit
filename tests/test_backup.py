"""Backup and restore drill: encrypted, complete, verified, and refused where it would be unsafe."""
from __future__ import annotations

import pytest

from cockpit import audit, secretstore
from cockpit import backup as BK
from cockpit import db as DB

PW = "eine lange backup passphrase"


def _fill(lay):
    (lay.documents / "2026" / "beleg.pdf").parent.mkdir(parents=True)
    (lay.documents / "2026" / "beleg.pdf").write_bytes(b"%PDF-1.4 Beleg Hafenkante")
    with DB.session(lay) as con:
        audit.log(con, "probe", note="vor dem Backup")


def test_roundtrip_real(real, tmp_path, keyring_store):
    _fill(real)
    out = BK.create(real, tmp_path / "backups", PW)
    data = out.read_bytes()
    assert data[:4] == BK.MAGIC
    assert b"Beleg Hafenkante" not in data and b"manifest" not in data
    assert DB.key_for(real).encode() not in data            # the key travels only encrypted

    keyring_store.clear()                                    # a new machine: no key in its store
    rep = BK.restore(out, tmp_path / "restored", PW, install_key=True)
    assert rep["integrity"] == "ok" and rep["db_encrypted"] and rep["key_installed"]
    assert rep["protokoll_entries"] == 1                     # the "probe"; the backup entry is written after the snapshot
    restored = tmp_path / "restored"
    assert (restored / "dokumente" / "2026" / "beleg.pdf").read_bytes() == b"%PDF-1.4 Beleg Hafenkante"
    assert DB.is_encrypted(restored / "cockpit.db")
    assert not (restored / "db_key").exists() and not (restored / ".restore.tar").exists()
    assert secretstore.get(secretstore.DB_KEY, scope=real.data_id)


def test_backup_is_logged_and_leaves_no_plain_copies(real, tmp_path):
    out = BK.create(real, tmp_path / "b", PW)
    assert list(real.tmp.iterdir()) == []
    with DB.session(real) as con:
        assert audit.last(con, "backup")["note"].startswith(out.name)


def test_wrong_passphrase(real, tmp_path):
    out = BK.create(real, tmp_path / "b", PW)
    with pytest.raises(BK.BadBackup, match="wrong passphrase"):
        BK.restore(out, tmp_path / "r", "falsch falsch falsch")


def test_truncated_backup_fails(real, tmp_path):
    out = BK.create(real, tmp_path / "b", PW)
    out.write_bytes(out.read_bytes()[:-20])
    with pytest.raises(BK.BadBackup):
        BK.restore(out, tmp_path / "r", PW)


def test_restore_only_into_an_empty_folder(real, tmp_path):
    out = BK.create(real, tmp_path / "b", PW)
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "x").write_text("x")
    with pytest.raises(BK.BackupError, match="not empty"):
        BK.restore(out, tmp_path / "r", PW)


def test_never_into_a_repo(real, tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    with pytest.raises(BK.BackupError, match="git repository"):
        BK.create(real, tmp_path / "repo" / "backups", PW)
    out = BK.create(real, tmp_path / "b", PW)
    with pytest.raises(BK.BackupError, match="git repository"):
        BK.restore(out, tmp_path / "repo" / "restore", PW)


def test_backup_not_inside_the_data_folder(real):
    with pytest.raises(BK.BackupError, match="inside the data folder"):
        BK.create(real, real.root / "backups", PW)


def test_install_key_never_overwrites(real, tmp_path, keyring_store):
    out = BK.create(real, tmp_path / "b", PW)
    secretstore.put(secretstore.DB_KEY, DB.new_key(), scope=real.data_id)   # a different key for the same folder
    with pytest.raises(BK.BackupError, match="different key"):
        BK.restore(out, tmp_path / "r", PW, install_key=True)


def test_restore_on_a_server_hands_the_key_to_a_pipe_never_to_a_terminal(real, tmp_path, keyring_store, monkeypatch):
    import io
    import sys
    from types import SimpleNamespace

    from cockpit import cli
    key = DB.key_for(real)
    out = BK.create(real, tmp_path / "b", PW)
    keyring_store.clear()                                    # the server has no keyring
    pipe = io.BytesIO()
    rep = BK.restore(out, tmp_path / "r", PW, key_out=pipe)
    assert pipe.getvalue() == key.encode() and rep["key_installed"] == "an die Pipe übergeben"
    assert not keyring_store and not (tmp_path / "r" / "db_key").exists()
    # the command refuses when its output is a terminal
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(isatty=lambda: True, buffer=io.BytesIO()))
    with pytest.raises(SystemExit, match="Pipe"):
        cli.cmd_restore(SimpleNamespace(file=str(out), target=str(tmp_path / "r2"), install_key=False,
                                        schluessel_an_pipe=True))


def test_demo_roundtrip(demo, tmp_path):
    out = BK.create(demo, tmp_path / "b", PW)
    rep = BK.restore(out, tmp_path / "r", PW)
    assert rep["kind"] == "demo" and not rep["db_encrypted"] and rep["integrity"] == "ok"


def test_passphrase_rules(monkeypatch):
    with pytest.raises(BK.BackupError, match="no backup passphrase"):
        BK.passphrase()
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "kurz")
    with pytest.raises(BK.BackupError, match="shorter"):
        BK.passphrase()
