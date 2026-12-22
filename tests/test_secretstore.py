"""Secrets come from env, file or keyring; no value ever reaches the database, a log or the screen."""
from __future__ import annotations

import logging

from cockpit import secretstore as S


def test_order_env_file_keyring(tmp_path, monkeypatch, keyring_store):
    keyring_store[(S.SERVICE, S.BACKUP_PASS)] = "from-keyring"
    assert S.get(S.BACKUP_PASS) == "from-keyring" and S.source(S.BACKUP_PASS) == "keyring"
    f = tmp_path / "pw"
    f.write_text("from-file\n")
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE_FILE", str(f))
    assert S.get(S.BACKUP_PASS) == "from-file" and S.source(S.BACKUP_PASS) == "file"
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "from-env")
    assert S.get(S.BACKUP_PASS) == "from-env" and S.source(S.BACKUP_PASS) == "env"


def test_missing_file_does_not_fall_through(monkeypatch, keyring_store, tmp_path):
    keyring_store[(S.SERVICE, S.BACKUP_PASS)] = "from-keyring"
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE_FILE", str(tmp_path / "missing"))
    assert S.get(S.BACKUP_PASS) is None


def test_env_secrets_are_read_only(monkeypatch, keyring_store):
    monkeypatch.setenv("COCKPIT_BACKUP_PASSPHRASE", "from-env")
    assert S.put(S.BACKUP_PASS, "other") is False
    assert keyring_store == {}


def test_no_keyring_means_nothing_stored(monkeypatch):
    monkeypatch.setenv("COCKPIT_KEYRING", "0")
    assert S.put(S.BACKUP_PASS, "x" * 20) is False
    assert S.get(S.BACKUP_PASS) is None


def test_describe_never_contains_a_value(keyring_store, caplog):
    secret = "ganz-geheimer-wert-123456"  # gitleaks:allow (an invented test value)
    caplog.set_level(logging.DEBUG)
    S.put(S.BACKUP_PASS, secret)
    S.put(S.DB_KEY, "a" * 64, scope="abcd")
    rows = S.describe(scope="abcd")
    assert secret not in repr(rows) and "a" * 64 not in repr(rows)
    assert {r["name"]: r["set"] for r in rows}[S.BACKUP_PASS] is True
    assert secret not in caplog.text


def test_selftest_cleans_up(keyring_store):
    assert S.selftest()["ok"] is True
    assert keyring_store == {}
