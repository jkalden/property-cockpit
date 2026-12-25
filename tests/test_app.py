"""The web app's locks: host check, login, lockout, Origin check, security headers."""
from __future__ import annotations

from conftest import ORIGIN, PASS
from fastapi.testclient import TestClient

from cockpit import audit, auth
from cockpit import db as DB
from cockpit.app import create_app, host_of, origin_allowed


def test_home_needs_login(real):
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert c.post("/logout", headers=ORIGIN).status_code == 401


def test_login_and_home(client, real):
    r = client.get("/")
    assert r.status_code == 200 and "Fällig in den nächsten 14 Tagen" in r.text and 'class="tabbar"' in r.text
    r = client.get("/betrieb")
    assert "Datenbank verschlüsselt" in r.text and ">ja<" in r.text.replace("</dd>", "<")
    with DB.session(real) as con:
        assert audit.last(con, "login")["actor"] == "owner"


def test_cookie_is_strict_and_httponly(real):
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    r = c.post("/login", data={"passphrase": PASS}, headers=ORIGIN, follow_redirects=False)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_wrong_passphrase_and_lockout(real):
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    for _ in range(auth.LOCKOUT_FAILS):
        assert c.post("/login", data={"passphrase": "falsch"}, headers=ORIGIN).status_code == 401
    r = c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    assert r.status_code == 429                                # even the right one, during the lockout


def test_unknown_host_gets_421(client):
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 421
    assert client.get("/healthz", headers={"Host": "cockpit.tailnet.example"}).status_code == 200


def test_post_without_or_with_foreign_origin_is_refused(real):
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    assert c.post("/login", data={"passphrase": PASS}).status_code == 403
    r = c.post("/login", data={"passphrase": PASS}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert c.post("/login", data={"passphrase": PASS}, headers={"Origin": "null"}).status_code == 403


def test_logout_ends_the_session(client):
    assert client.post("/logout", headers=ORIGIN, follow_redirects=False).status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
    assert r.headers["cache-control"] == "no-store" and r.headers["x-frame-options"] == "DENY"
    # "no-referrer" would make browsers send Origin: null on form posts, which the Origin check refuses
    assert r.headers["referrer-policy"] == "same-origin"
    assert "<script" not in r.text                              # no inline script anywhere


def test_demo_banner(demo):
    auth.set_passphrase(demo, PASS)
    c = TestClient(create_app())
    c.post("/login", data={"passphrase": PASS}, headers=ORIGIN)
    assert "DEMO" in c.get("/").text


def test_login_page_has_no_tabbar(real):
    auth.set_passphrase(real, PASS)
    t = TestClient(create_app()).get("/login").text
    assert 'class="tabbar"' not in t and "Abmelden" not in t


def test_more_page(client):
    t = client.get("/mehr").text
    assert "Betrieb und Sicherheit" in t and "Kontoauszug importieren" in t
    # overview, VAT, books and "Frag Claude" are linked only there, so the desktop navigation needs it as well
    assert 'href="/mehr"' in client.get("/").text.split('class="nav"')[1].split("</nav>")[0]


TS = "cockpit-pc.tailnet.example"


def test_tailscale_login_is_required_through_the_vpn(real, monkeypatch):
    monkeypatch.setenv("COCKPIT_ALLOWED_HOSTS", TS)
    monkeypatch.setenv("COCKPIT_TAILSCALE_LOGIN", "Owner@Mail.example")
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    via_vpn = {"Host": TS}
    assert c.get("/login", headers=via_vpn).status_code == 403                       # no login header
    assert c.get("/login", headers={**via_vpn, "Tailscale-User-Login": "someone@mail.example"}).status_code == 403
    assert c.get("/login", headers={**via_vpn, "Tailscale-User-Login": "owner@mail.example"}).status_code == 200
    # a forged loopback Host does not skip the check (behind Serve every request comes from 127.0.0.1 anyway)
    assert c.get("/login", headers={"Host": "127.0.0.1:8040"}).status_code == 403
    assert c.get("/login", headers={"Host": "localhost", "Tailscale-User-Login": "owner@mail.example"}).status_code \
        == 200
    r = c.post("/login", data={"passphrase": PASS}, follow_redirects=False,
               headers={**via_vpn, "Tailscale-User-Login": "owner@mail.example", "Origin": f"https://{TS}"})
    assert r.status_code == 303


def test_https_headers_when_secure(real, monkeypatch):
    monkeypatch.setenv("COCKPIT_SECURE_COOKIE", "1")
    auth.set_passphrase(real, PASS)
    c = TestClient(create_app())
    assert c.get("/login").headers["strict-transport-security"] == "max-age=31536000"
    r = c.post("/login", data={"passphrase": PASS}, headers=ORIGIN, follow_redirects=False)
    assert "secure" in r.headers["set-cookie"].lower()


def test_host_and_origin_parsing():
    assert host_of("[::1]:8040") == "::1" and host_of("Cockpit.Tailnet.Example:443") == "cockpit.tailnet.example"
    allowed = {".tailnet.example"}
    assert origin_allowed("https://cockpit.tailnet.example", allowed)
    assert origin_allowed("http://127.0.0.1:8040", allowed)
    assert not origin_allowed("https://tailnet.example.evil.example", allowed)
    assert not origin_allowed("file://", allowed)
