"""Secrets: from the environment, from a file, or from the OS keyring, in that order. Never from the repository, the
database, a log, a prompt or a backup (the one exception: the database key travels inside the encrypted backup, see
backup.py).

Each secret has one environment variable `COCKPIT_<NAME>` and a file variant `COCKPIT_<NAME>_FILE` (for a server,
e.g. a systemd credential). On the desktop the keyring is the Windows Credential Manager, service "cockpit".

  1. `COCKPIT_<NAME>`       set and not empty: that value.
  2. `COCKPIT_<NAME>_FILE`  set: the file's content. A missing file gives nothing and does not fall through.
  3. the OS keyring, if a usable backend exists and `COCKPIT_KEYRING` is not "0".

The database key is stored per data folder (`db_key-<data_id>`), so a second data folder can never overwrite the key
of the first one.

Ported from mail-to-ledger (secretstore.py). No function here logs a value; only `get` returns one.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

SERVICE = "cockpit"
DB_KEY = "db_key"
BACKUP_PASS = "backup_passphrase"
WEBHOOK_SECRET = "webhook_secret"
ANTHROPIC_KEY = "anthropic_api_key"
IMAP_PASSWORD = "imap_password"
BANK_PIN = "bank_pin"                    # one per bank login, stored as bank_pin-<login name>
FINTS_PRODUKT = "fints_produkt_id"       # the product id the Deutsche Kreditwirtschaft registers for this program

ENV = {
    IMAP_PASSWORD: "COCKPIT_IMAP_PASSWORD",  # gitleaks:allow (a variable name, not a password)
    BANK_PIN: "COCKPIT_BANK_PIN",  # gitleaks:allow (a variable name; set it only when there is a single bank login)
    FINTS_PRODUKT: "COCKPIT_FINTS_PRODUKT_ID",
    DB_KEY: "COCKPIT_DB_KEY",
    BACKUP_PASS: "COCKPIT_BACKUP_PASSPHRASE",
    WEBHOOK_SECRET: "COCKPIT_WEBHOOK_SECRET",  # gitleaks:allow (a variable name, not a secret)
    ANTHROPIC_KEY: "COCKPIT_ANTHROPIC_API_KEY",  # gitleaks:allow (a variable name, not a key)
}

# Secrets the owner types in with `cockpit set-secret`. The database key is generated, never typed.
TYPED = (BACKUP_PASS, WEBHOOK_SECRET, ANTHROPIC_KEY, IMAP_PASSWORD, FINTS_PRODUKT)

def _keyring():
    if os.environ.get("COCKPIT_KEYRING") == "0":
        return None
    try:
        import keyring
        backend = keyring.get_keyring()
    except Exception:
        return None
    mod = type(backend).__module__ or ""
    if mod.startswith("keyring.backends.fail") or mod.startswith("keyring.backends.null"):
        return None
    return keyring


def _env_name(name: str) -> str:
    try:
        return ENV[name]
    except KeyError:
        raise KeyError(f"unknown secret {name!r}") from None


def _entry(name: str, scope: Optional[str]) -> str:
    return f"{name}-{scope}" if scope else name


def _read_file(path: str) -> Optional[str]:
    try:
        v = Path(path).read_text(encoding="utf-8").rstrip("\r\n")
    except OSError:
        return None
    return v or None


def source(name: str, scope: Optional[str] = None) -> str:
    """Where `get` would read from: "env", "file", "keyring" or "none"."""
    var = _env_name(name)
    if os.environ.get(var):
        return "env"
    if os.environ.get(var + "_FILE"):
        return "file"
    kr = _keyring()
    if kr is not None:
        try:
            if kr.get_password(SERVICE, _entry(name, scope)):
                return "keyring"
        except Exception:
            pass
    return "none"


def get(name: str, scope: Optional[str] = None) -> Optional[str]:
    var = _env_name(name)
    v = os.environ.get(var)
    if v:
        return v
    fp = os.environ.get(var + "_FILE")
    if fp:
        return _read_file(fp)
    kr = _keyring()
    if kr is None:
        return None
    try:
        return kr.get_password(SERVICE, _entry(name, scope)) or None
    except Exception:
        return None


def writable(name: str) -> bool:
    var = _env_name(name)
    if os.environ.get(var) or os.environ.get(var + "_FILE"):
        return False
    return _keyring() is not None


def put(name: str, value: str, scope: Optional[str] = None) -> bool:
    """Store in the keyring. False (nothing changed) when the secret comes from the environment or a file, or when
    there is no keyring. Never raises, never logs the value."""
    if not writable(name):
        log.info("secret %s is read-only here (%s); not stored", name, source(name, scope))
        return False
    try:
        _keyring().set_password(SERVICE, _entry(name, scope), value)
        return True
    except Exception as e:
        log.warning("secret %s: the keyring write failed (%s)", name, type(e).__name__)
        return False


def backend_name() -> str:
    kr = _keyring()
    if kr is None:
        return "none"
    try:
        return type(kr.get_keyring()).__name__
    except Exception:
        return "none"


def describe(scope: Optional[str] = None) -> list[dict]:
    """One row per secret: its variables, where it comes from, whether it is set. Never a value."""
    out = []
    for name, var in ENV.items():
        if name == BANK_PIN:
            continue                    # per bank login; the bank page says which logins have one
        sc = scope if name == DB_KEY else None
        out.append({"name": name, "env": var, "source": source(name, sc), "set": get(name, sc) is not None,
                    "writable": writable(name)})
    return out


def selftest() -> dict:
    """Can the keyring store and read back a value? Uses a throwaway entry and always removes it."""
    kr = _keyring()
    if kr is None:
        return {"keyring": "none", "ok": None}
    probe = "selftest"
    try:
        kr.set_password(SERVICE, probe, "ok")
        ok = kr.get_password(SERVICE, probe) == "ok"
    except Exception as e:
        return {"keyring": backend_name(), "ok": False, "error": type(e).__name__}
    finally:
        try:
            kr.delete_password(SERVICE, probe)
        except Exception:
            pass
    return {"keyring": backend_name(), "ok": ok}
