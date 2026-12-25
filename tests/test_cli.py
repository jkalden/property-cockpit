"""The command line, end to end on throwaway folders (no prompts: getpass is replaced)."""
from __future__ import annotations

import json

import pytest

from cockpit import cli, paths, secretstore
from cockpit import db as DB


def test_init_data_real_puts_the_key_in_the_store(tmp_path, keyring_store, capsys):
    assert cli.main(["init-data", str(tmp_path / "data")]) == 0
    lay = paths.layout_of(tmp_path / "data")
    assert lay.kind == "real" and DB.is_encrypted(lay.db)
    assert secretstore.get(secretstore.DB_KEY, scope=lay.data_id)
    out = capsys.readouterr().out
    assert secretstore.get(secretstore.DB_KEY, scope=lay.data_id) not in out


def test_init_data_real_refuses_without_keyring(tmp_path, monkeypatch):
    monkeypatch.setenv("COCKPIT_KEYRING", "0")
    with pytest.raises(SystemExit, match="Tresor"):
        cli.main(["init-data", str(tmp_path / "data")])
    assert not (tmp_path / "data").exists()


def test_init_data_refuses_a_repo(tmp_path):
    (tmp_path / "r" / ".git").mkdir(parents=True)
    assert cli.main(["init-data", str(tmp_path / "r" / "data")]) == 2


def test_check_reports_encryption(real, capsys):
    assert cli.main(["check"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["db_encrypted"] and rep["integrity"] == "ok" and rep["cipher_version"] and not rep["inside_git_repo"]


def test_set_secret_and_backup_and_restore(real, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "eine lange backup passphrase")
    assert cli.main(["set-secret", "backup_passphrase"]) == 0
    assert "eine lange backup passphrase" not in capsys.readouterr().out
    assert cli.main(["backup", "--to", str(tmp_path / "b")]) == 0
    files = list((tmp_path / "b").glob("*.pcb"))
    assert len(files) == 1
    assert cli.main(["restore", str(files[0]), str(tmp_path / "probe")]) == 0
    assert '"integrity": "ok"' in capsys.readouterr().out


def test_backup_needs_a_target(real, monkeypatch):
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "eine lange backup passphrase")
    with pytest.raises(SystemExit, match="Kein Ziel"):
        cli.main(["backup"])


def test_the_mail_server_is_never_assumed(real, capsys):
    with pytest.raises(SystemExit):
        cli.main(["mail-einrichten", "--user", "postfach@mail.example"])
    assert "--host" in capsys.readouterr().err


def test_secrets_lists_no_values(real, monkeypatch, capsys):
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "eine lange backup passphrase")
    assert cli.main(["secrets"]) == 0
    out = capsys.readouterr().out
    assert "eine lange" not in out and "backup_passphrase" in out and "Quelle=env" in out
