"""Every test runs sealed off from this machine: an in-memory keyring, no COCKPIT_* variables from outside, a fresh
data folder under pytest's tmp_path, and no network (ported from mail-to-ledger)."""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PASS = "correct horse battery staple"
ORIGIN = {"Origin": "http://testserver"}


class NetworkBlocked(RuntimeError):
    """A test tried to leave the machine."""


def _loopback(host) -> bool:
    h = str(host or "").strip("[]").lower()
    return h in ("", "localhost", "::1") or h.startswith("127.")


def _block_network(monkeypatch) -> None:
    import socket
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def target(addr):
        return addr[0] if isinstance(addr, tuple) and addr else None

    def connect(self, addr):
        if isinstance(addr, tuple) and not _loopback(target(addr)):
            raise NetworkBlocked(f"a test tried to connect to {target(addr)}")
        return real_connect(self, addr)

    def connect_ex(self, addr):
        if isinstance(addr, tuple) and not _loopback(target(addr)):
            raise NetworkBlocked(f"a test tried to connect to {target(addr)}")
        return real_connect_ex(self, addr)

    def getaddrinfo(host, *a, **kw):
        if not _loopback(host):
            raise NetworkBlocked(f"a test tried to resolve {host}")
        return real_getaddrinfo(host, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def keyring_store(tmp_path, monkeypatch) -> dict:
    """The fake keyring's store, {(service, name): value}."""
    store: dict = {}
    fake = types.ModuleType("keyring")
    fake.get_password = lambda service, name: store.get((service, name))
    fake.set_password = lambda service, name, value: store.__setitem__((service, name), value)

    def delete_password(service, name):
        store.pop((service, name))
    fake.delete_password = delete_password
    fake.get_keyring = lambda: fake
    monkeypatch.setitem(sys.modules, "keyring", fake)

    for k in list(os.environ):
        if k.startswith("COCKPIT_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("COCKPIT_ALLOWED_HOSTS", "testserver,cockpit.tailnet.example")
    _block_network(monkeypatch)
    return store


def make_data(tmp_path, monkeypatch, kind: str = "real"):
    """A fresh, migrated data folder of `kind`, set as COCKPIT_DATA_DIR. Real folders get a key in the fake keyring."""
    from cockpit import db as DB
    from cockpit import paths, secretstore
    lay = paths.init_data_dir(tmp_path / f"data-{kind}", kind)
    key = None
    if kind == "real":
        key = DB.new_key()
        assert secretstore.put(secretstore.DB_KEY, key, scope=lay.data_id)
    DB.create(lay, key)
    monkeypatch.setenv(paths.DATA_ENV, str(lay.root))
    return lay


@pytest.fixture
def real(tmp_path, monkeypatch):
    return make_data(tmp_path, monkeypatch, "real")


@pytest.fixture
def demo(tmp_path, monkeypatch):
    return make_data(tmp_path, monkeypatch, "demo")


@pytest.fixture
def client(real):
    """A logged-in TestClient on a real (encrypted) data folder."""
    from fastapi.testclient import TestClient

    from cockpit import auth
    from cockpit.app import create_app
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    r = c.post("/login", data={"passphrase": PASS}, headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303, r.text
    return c
