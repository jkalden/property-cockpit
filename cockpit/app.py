"""The web app: server-rendered pages, one port, bound to 127.0.0.1.

From the phone the app is reached through the VPN (Tailscale Serve terminates HTTPS and forwards to localhost). Only
requests for a known Host are served: localhost, 127.0.0.1, ::1 and the names in `COCKPIT_ALLOWED_HOSTS`
(comma-separated; an entry starting with a dot allows that suffix). Anything else gets 421.

Everything except /healthz, the login page and /static needs a session.

CSRF: every request that changes something (POST, PUT, PATCH, DELETE) must carry an `Origin` header whose host is
an allowed host. Browsers send Origin on every POST and a cross-site page cannot forge it; together with the
SameSite=Strict cookie that closes CSRF without JavaScript, so plain HTML forms work. Requests without Origin are
refused. (mail-to-ledger uses a custom header instead; that needs JavaScript on every form.)
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import __version__, audit, auth, buecher, paths, secretstore
from . import db as DB

OPEN_PATHS = ("/healthz", "/login", "/static/")
HOOK_PREFIX = "/api/hooks/"
ABO_PREFIX = "/kalender/abo/"
UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


def host_of(header: str) -> str:
    """The host name of a Host header, without the port ("[::1]:8000" -> "::1")."""
    h = (header or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h[1:]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def host_allowed(host: str, allowed: set) -> bool:
    if host in LOOPBACK_HOSTS or host in allowed:
        return True
    return any(a.startswith(".") and host.endswith(a) for a in allowed)


def origin_allowed(origin: str, allowed: set) -> bool:
    if not origin or origin == "null":
        return False
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and host_allowed((parts.hostname or "").lower(), allowed)


def create_app() -> FastAPI:
    lay = paths.current()
    with DB.session(lay) as con:
        DB.migrate(con)
        buecher.ableiten(con)

    templates = Jinja2Templates(directory=str(paths.TEMPLATES_DIR))
    allowed = {h.strip().lower() for h in (os.environ.get("COCKPIT_ALLOWED_HOSTS") or "").split(",") if h.strip()}
    hook_hosts = {h.strip().lower() for h in (os.environ.get("COCKPIT_WEBHOOK_HOSTS") or "").split(",") if h.strip()}
    secure_cookie = os.environ.get("COCKPIT_SECURE_COOKIE") == "1"
    # Behind Tailscale Serve: the login name Serve vouches for. Serve sets `Tailscale-User-Login` on requests from
    # the tailnet and drops any copy a client sends (tailscale.com/kb/1312/serve). Set, EVERY request must carry
    # exactly this login, also on this machine (open the ts.net address there too): behind Serve all requests come
    # from 127.0.0.1, and the Host header is the client's to choose, so neither can tell "local" apart. Only the
    # signed hook is exempt (it carries its own HMAC). Devices without a user login (tagged, shared) get no header
    # and are refused.
    tailscale_login = (os.environ.get("COCKPIT_TAILSCALE_LOGIN") or "").strip().lower()
    app = FastAPI(title="Cockpit", docs_url=None, redoc_url=None, openapi_url=None)

    def page(request: Request, name: str, status_code: int = 200, **ctx) -> Response:
        ctx.update(demo=lay.kind == "demo", version=__version__, path=request.url.path,
                   logged_in=name != "login.html")
        return templates.TemplateResponse(request, name, ctx, status_code=status_code)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        resp = _check(request)
        if resp is None:
            try:
                resp = await call_next(request)
            finally:
                # The one place where the books follow their sources: after every request that may have changed one.
                # Pages (GET) only read them.
                if request.method in UNSAFE:
                    await run_in_threadpool(_buecher_nachziehen)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # not "no-referrer": with it, browsers send `Origin: null` on form posts and the Origin check refuses them
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Frame-Options"] = "DENY"
        if secure_cookie:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

    def _buecher_nachziehen() -> None:
        with DB.session(lay) as con:
            buecher.ableiten(con)

    def _check(request: Request):
        path = request.url.path
        hook = path.startswith(HOOK_PREFIX)
        host = host_of(request.headers.get("host") or "")
        # n8n's hosts may call the hooks and /healthz (the watchdog; it says only "ok" or "database unavailable")
        if not host_allowed(host, allowed | hook_hosts if hook or path == "/healthz" else allowed):
            return PlainTextResponse("unknown host", status_code=421)
        if tailscale_login and not hook:
            login = (request.headers.get("tailscale-user-login") or "").strip().lower()
            if login != tailscale_login:
                return PlainTextResponse("not your tailnet login", status_code=403)
        if hook:
            # authenticated by the HMAC signature in jobs.check_hook, not by a session or an Origin
            return None if request.method == "POST" else PlainTextResponse("method not allowed", status_code=405)
        if path.startswith(ABO_PREFIX):
            # the calendar feed: authenticated by the secret token in the URL, read-only
            return None if request.method in ("GET", "HEAD") else PlainTextResponse("method not allowed",
                                                                                   status_code=405)
        if request.method in UNSAFE and not origin_allowed(request.headers.get("origin") or "", allowed):
            return PlainTextResponse("missing or foreign Origin", status_code=403)
        if any(path == p or (p.endswith("/") and path.startswith(p)) for p in OPEN_PATHS):
            return None
        with DB.session(lay) as con:
            ok = auth.valid_session(con, request.cookies.get(auth.COOKIE))
        if ok:
            return None
        if request.method in ("GET", "HEAD"):
            return RedirectResponse("/login", status_code=303)
        return PlainTextResponse("log in first", status_code=401)

    @app.get("/healthz")
    def healthz():
        try:
            with DB.session(lay) as con:
                con.execute("SELECT 1").fetchone()
        except Exception:
            return PlainTextResponse("database unavailable", status_code=503)
        return PlainTextResponse("ok")

    @app.get("/login")
    def login_page(request: Request):
        return page(request, "login.html", error=None, no_passphrase=not auth.passphrase_set(lay))

    @app.post("/login")
    def login(request: Request, passphrase: str = Form("")):
        with DB.session(lay) as con:
            if auth.locked_out(con):
                audit.log(con, "login_refused_lockout")
                return page(request, "login.html", status_code=429, no_passphrase=False,
                            error=f"Zu viele Fehlversuche. Bitte {auth.LOCKOUT_MIN} Minuten warten.")
            ok = auth.passphrase_set(lay) and auth.check_passphrase(lay, passphrase)
            auth.record_attempt(con, ok)
            if not ok:
                return page(request, "login.html", status_code=401, no_passphrase=not auth.passphrase_set(lay),
                            error="Passphrase falsch.")
            token = auth.new_session(con)
            audit.log(con, "login", actor=audit.OWNER)
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", secure=secure_cookie, path="/")
        return resp

    @app.post("/logout")
    def logout(request: Request):
        with DB.session(lay) as con:
            auth.end_session(con, request.cookies.get(auth.COOKIE))
            audit.log(con, "logout", actor=audit.OWNER)
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(auth.COOKIE, path="/")
        return resp

    @app.get("/")
    def home(request: Request):
        from datetime import date, timedelta

        from . import fristen
        from . import mieten as M
        from . import stammdaten as S
        from . import vertraege as V
        from .web_fristen import ablauf_hinweise
        heute = date.today()
        with DB.session(lay) as con:
            bald = fristen.kalender(con, heute, heute + timedelta(days=14), offen_nur=True)
            ablaeufe = ablauf_hinweise(con)
            props, _ = M.vorschlaege(con)
            miet_hinweise = M.hinweise(con)
            pruef_offen = con.execute("SELECT count(*) FROM pruefpunkt WHERE erledigt_am IS NULL AND "
                                      "archiviert_am IS NULL").fetchone()[0]
            pruef_hinweise = len(S.hinweise(con)) + len(fristen.hinweise(con)) + len(V.hinweise(con))
            from . import bank
            bank_hinweise = bank.hinweise(con, heute)
        return page(request, "home.html", bald=bald, ablaeufe=ablaeufe, heute=heute, vorschlaege=len(props),
                    mieten=miet_hinweise[:6], pruef_offen=pruef_offen, pruef_hinweise=pruef_hinweise,
                    bank_hinweise=bank_hinweise)

    @app.get("/mehr")
    def mehr(request: Request):
        return page(request, "mehr.html")

    def sicherheit(con) -> dict:
        return {"kind": lay.kind, "data_id": lay.data_id,
                "db_encrypted": lay.db.exists() and DB.is_encrypted(lay.db),
                "keyring": secretstore.backend_name(), "secrets": secretstore.describe(scope=lay.data_id),
                "last_backup": audit.last(con, "backup"), "entries": audit.recent(con, 20),
                "tailscale_login": bool(tailscale_login), "secure_cookie": secure_cookie}

    app.state.sicherheit = sicherheit

    from . import (
        web,
        web_bank,
        web_buecher,
        web_eingang,
        web_erklaerungen,
        web_fristen,
        web_markt,
        web_mieten,
        web_ueberblick,
        web_vertraege,
    )
    web_ueberblick.register(app, lay, page)
    web_markt.register(app, lay, page)
    web_bank.register(app, lay, page)
    web_buecher.register(app, lay, page)
    web_erklaerungen.register(app, lay, page)
    web_eingang.register(app, lay, page)
    web_fristen.register(app, lay, page)
    web_mieten.register(app, lay, page)
    web_vertraege.register(app, lay, page)
    web.register(app, lay, page)

    app.mount("/static", StaticFiles(directory=str(paths.STATIC_DIR)), name="static")
    return app
