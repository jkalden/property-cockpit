---
title: Sicherheit und Zugang
type: system
status: zu-pruefen
updated: 2026-12-03
code: [cockpit/app.py, cockpit/auth.py, cockpit/cli.py, cockpit/web_fristen.py, cockpit/jobs.py, tests/test_app.py, tests/test_fristen.py, tests/test_guards.py]
quellen: [notes/tailscale.md, https://tailscale.com/kb/1312/serve]
---

# Sicherheit und Zugang

## Zweck

Wer an das Cockpit herankommt und wie. Drei Schlösser hintereinander: die App lauscht nur auf Loopback, das Handy
kommt nur über das VPN (Tailscale Serve), und jede Seite braucht eine Sitzung aus der Passphrase. Ein Schalter
ergänzt das um die Prüfung des Tailscale-Logins. Ausnahmen gibt es genau zwei: den signierten Hook und das
Kalender-Abo.

## Ablauf aus Sicht des Eigentümers

1. Einmalig `python -m cockpit set-passphrase` (verdeckte Eingabe zweimal, mindestens 12 Zeichen).
2. Ohne Tailscale-Sperre am PC `http://127.0.0.1:<port>` öffnen. Mit Sperre überall, auch am PC, die
   `https://…ts.net`-Adresse aus Tailscale Serve (Einrichtung: `notes/tailscale.md`). Ohne Sitzung leitet jede Seite
   auf `/login` um.
3. Passphrase eingeben; die Sitzung hält 30 Tage und verlängert sich bei Nutzung. „Abmelden“ beendet sie.
4. Die Seite „Betrieb“ zeigt unter „Sicherheit“, ob Tailscale-Login und HTTPS-Cookie aktiv sind.

## Regeln im Code

**Bindung an Loopback** (`cli._serve()`): Host muss `127.0.0.1`, `::1` oder `localhost` sein, sonst Abbruch.
uvicorn läuft mit `proxy_headers=False`. `serve` hat Port 8040 voreingestellt, `demo` 8041.

**Guard-Middleware** (`create_app()` → `guard()`/`_check()` in `app.py`), Reihenfolge:

1. **Host** (`host_of()`, `host_allowed()`): erlaubt sind Loopback-Namen und `COCKPIT_ALLOWED_HOSTS`
   (kommagetrennt; ein Eintrag mit führendem Punkt erlaubt die Endung). Sonst **421** „unknown host“. Für
   `/api/hooks/…` und `/healthz` (Wächter in n8n) zählen zusätzlich die Namen aus `COCKPIT_WEBHOOK_HOSTS`.
2. **Tailscale-Login** (nur wenn `COCKPIT_TAILSCALE_LOGIN` gesetzt ist): Für jede Anfrage außer dem Hook muss der
   Header `Tailscale-User-Login` (ohne Groß/klein) genau diesem Login entsprechen, sonst **403**, auch bei
   `Host: localhost`. Grund: Hinter Serve kommt jede Anfrage von 127.0.0.1, und den Host wählt der Absender; „lokal“
   lässt sich daran nicht sicher erkennen. Geräte ohne Nutzer-Login (getaggt, geteilt) bekommen keinen Header und
   bleiben draußen. Laut Code-Kommentar und `notes/tailscale.md` setzt Serve den Header selbst und entfernt Kopien
   vom Client.
3. **Hook** `/api/hooks/…`: nur POST (sonst 405), keine Sitzung, kein Origin; geprüft wird die HMAC-Signatur in
   `jobs.check_hook()` ([ablaeufe-und-n8n](ablaeufe-und-n8n.md)).
4. **Kalender-Abo** `/kalender/abo/<token>.ics`: nur GET/HEAD (sonst 405), keine Sitzung. Das Token wird nur als
   SHA-256 in `settings.kalender_token_hash` gespeichert und mit `secrets.compare_digest` verglichen, falsches Token
   → 404. Eine neue Abo-Adresse (Betrieb-Seite) macht die alte ungültig und wird nur einmal angezeigt.
5. **Origin** bei POST, PUT, PATCH, DELETE (`origin_allowed()`): Schema http/https und Host erlaubt; fehlt der
   Header oder ist er `null` → **403**. Das gilt auch für `POST /login`.
6. **Offene Pfade** ohne Sitzung: `/healthz`, `/login`, `/static/…`.
7. **Sitzung** (`auth.valid_session()`): sonst GET/HEAD → 303 auf `/login`, alles andere → 401.

**Header auf jeder Antwort**: `Content-Security-Policy` (`default-src 'self'; img-src 'self' data:; style-src 'self';
script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`), `X-Content-Type-Options: nosniff`,
`Referrer-Policy: same-origin` (nicht `no-referrer`, weil Browser dann `Origin: null` schicken und die Origin-Prüfung
jedes Formular ablehnen würde), `Cache-Control: no-store`, `X-Frame-Options: DENY`, und nur mit
`COCKPIT_SECURE_COOKIE=1` zusätzlich `Strict-Transport-Security: max-age=31536000`. FastAPIs `/docs`, `/redoc` und
`/openapi.json` sind abgeschaltet.

**Passphrase** (`auth.py`): nur als scrypt-Hash (n=2^15, r=8, p=1, 32 Byte, 16 Byte Salz) in `auth.json` im
Datenordner, Dateirechte 600 wo möglich; Vergleich mit `hmac.compare_digest`. Ändern nur über die Kommandozeile.

**Sitzungen**: Token `secrets.token_urlsafe(32)`, in der Tabelle `sessions` nur sein SHA-256. Laufzeit 30 Tage
(`SESSION_DAYS`); wird die Sitzung nach mehr als einer Stunde wieder benutzt, rücken `last_seen_at` und Ablauf nach.
Logout löscht die Zeile. Cookie `cockpit_session`: `HttpOnly`, `SameSite=Strict`, `Path=/`, `Secure` nur mit
`COCKPIT_SECURE_COOKIE=1`.

**Sperre** (`locked_out()`): Sind die letzten fünf Versuche der letzten 15 Minuten alle fehlgeschlagen, antwortet
`POST /login` mit 429 und schreibt `login_refused_lockout` ins Protokoll. Die Sperre gilt global, nicht je Gerät.
Jeder Versuch landet in `login_attempts`; erfolgreiche Anmeldung und Abmeldung im Protokoll (`login`, `logout`).

## Daten

`auth.json` (Datenordner), Tabellen `sessions`, `login_attempts`, `settings` (Abo-Token-Hash), `protokoll`.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

- Bis 02.12.2026 entfiel die Tailscale-Prüfung bei einem Loopback-Host; ein selbst gesetzter `Host: localhost`
  hätte sie umgangen (die Passphrase blieb). Behoben, Test in `tests/test_app.py`.
- Das Verhalten von Serve beim Header `Tailscale-User-Login` ist aus der Tailscale-Doku übernommen, nicht im Test
  gegen echtes Serve geprüft.
- Abgelaufene Zeilen in `sessions` und alte `login_attempts` werden nie aufgeräumt.

## Tests

- `tests/test_app.py`: Anmeldepflicht, Login, Cookie Strict/HttpOnly, falsche Passphrase und Sperre, 421 bei fremdem
  Host, POST ohne/mit fremdem Origin, Logout, Sicherheits-Header, Tailscale-Login übers VPN, HSTS/Secure,
  Host-/Origin-Zerlegung.
- `tests/test_fristen.py`: Kalender-Abo, Hook, `test_hook_host_needs_listing`.
- `tests/test_guards.py`: `test_server_binds_only_to_loopback`.

## Verwandte Seiten

[architektur](architektur.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [ablaeufe-und-n8n](ablaeufe-und-n8n.md) · [tests-und-ci](tests-und-ci.md)
