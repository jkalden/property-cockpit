---
title: Architektur
type: system
status: stabil
updated: 2026-12-25
code: [cockpit/app.py, cockpit/cli.py, cockpit/paths.py, cockpit/db.py, cockpit/web.py, cockpit/templates/base.html, cockpit/config/fristen.yaml, cockpit/config/ki.yaml, cockpit/config/ustva.yaml, cockpit/config/erklaerungen.yaml, cockpit/config/markt.yaml, scripts/start-cockpit.ps1, pyproject.toml]
quellen: []
---

# Architektur

## Zweck

Das Cockpit ist eine einzelne Python-Anwendung (Paket `cockpit/`): FastAPI mit serverseitig gerenderten
Jinja2-Seiten, eine SQLite-Datei (für echte Daten mit SQLCipher verschlüsselt), eine Kommandozeile und eine Handvoll
geplanter Abläufe. Es gibt einen Prozess, einen Port, einen Eigentümer. Die Seite gibt den Überblick; Einzelheiten
stehen auf den verlinkten Systemseiten.

## Module in `cockpit/`

| Modul | Aufgabe |
|---|---|
| `__main__.py`, `cli.py` | Einstieg `python -m cockpit …`; alle Befehle (siehe [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md), [demo](demo.md)) |
| `app.py` | `create_app()`: Guard-Middleware, Login/Logout, Startseite, `/mehr`, `/healthz`, bindet die `web_*`-Module ein |
| `auth.py` | Passphrase (scrypt), Sitzungen, Sperre nach Fehlversuchen ([sicherheit-und-zugang](sicherheit-und-zugang.md)) |
| `paths.py` | Datenordner aus `COCKPIT_DATA_DIR`, Markierungsdatei, Git-Sperre, Paketpfade |
| `secretstore.py` | Geheimnisse aus Umgebung, Datei oder OS-Tresor |
| `db.py` | Verbindung (SQLCipher/SQLite), Migrationen 1–14, `tx()` ([datenbank](datenbank.md)) |
| `audit.py` | Anhängen an das unveränderliche `protokoll` |
| `backup.py` | Verschlüsseltes Backup und Wiederherstellung ([backup-und-wiederherstellung](backup-und-wiederherstellung.md)) |
| `jobs.py` | Abläufe, `job_lauf`, signierter Hook für n8n ([ablaeufe-und-n8n](ablaeufe-und-n8n.md)) |
| `stammdaten.py`, `web.py` | Stammdaten, Anteile, Prüfliste ([stammdaten](../funktionen/stammdaten.md)) |
| `vertraege.py`, `leasedesk.py`, `web_vertraege.py` | Mietverträge; lease-desk-Datenbank nur lesend ([vertraege-und-lease-desk](../funktionen/vertraege-und-lease-desk.md)) |
| `fristen.py`, `feiertage.py`, `web_fristen.py` | Fristen aus Regeln, Feiertage HH/NI/SH, Kalender, Aufgaben, Betrieb-Seite, Hook-Route ([fristen-und-kalender](../funktionen/fristen-und-kalender.md)) |
| `mieten.py`, `csvimport.py`, `web_mieten.py` | Mietkontrolle (Soll/Ist), CSV-Kontoauszüge mit Spaltenprofil ([mietkontrolle](../funktionen/mietkontrolle.md), [csv-import](../funktionen/csv-import.md)) |
| `eingang.py`, `vorschlag.py`, `karten.py`, `ki.py`, `web_eingang.py` | Eingang: Aufnahme, Vorschlag (Regeln, dann Modellstufen), Entscheidung, Claude-Aufruf ohne Werkzeuge ([eingang-und-karten](../funktionen/eingang-und-karten.md), [ki-stufen-und-kosten](../funktionen/ki-stufen-und-kosten.md)) |
| `mail.py` | IMAP-Postfach nur lesend ([mail-eingang](../funktionen/mail-eingang.md)) |
| `bank.py`, `bank_fints.py`, `web_bank.py` | Kontoabruf über FinTS nur lesend; `bank_fints.py` ist die einzige Datei mit der FinTS-Bibliothek ([bank-fints](../funktionen/bank-fints.md)) |
| `buecher.py`, `ustva.py`, `web_buecher.py` | Einnahmen/Ausgaben (Zufluss-/Abfluss) und UStVA-Entwürfe ([buecher](../funktionen/buecher.md), [ustva](../funktionen/ustva.md)) |
| `erklaerungen.py`, `mailledger.py`, `exportpaket.py`, `web_erklaerungen.py` | Arbeitsblätter der Jahreserklärungen, Jahres-CSV aus mail-to-ledger, Exportpaket ([jahreserklaerungen](../funktionen/jahreserklaerungen.md)) |
| `ueberblick.py`, `objektwerte.py`, `frage.py`, `ki_frage.py`, `web_ueberblick.py` | Kennzahlen, Wertansätze und Maßnahmen, Frag Claude mit lesenden Werkzeugen ([ueberblick-und-frage](../funktionen/ueberblick-und-frage.md)) |
| `markt.py`, `web_markt.py` | Marktwerte nur aus Quellen des Katalogs, signierte Lieferung ([markt](../funktionen/markt.md)) |
| `samples/` | Erfundene Familie und Demo-Quellen ([demo](demo.md)) |
| `templates/`, `static/app.css` | Jinja2-Vorlagen (`base.html`, `_macros.html` …) und ein Stylesheet |
| `config/*.yaml` | Regelkataloge, siehe unten |

## Anfrageweg

```
Browser / iPhone (Tailscale Serve, HTTPS)  ──►  127.0.0.1:<port>  (uvicorn, proxy_headers=False)
                                                   │
                         guard-Middleware (app.py): Host → Tailscale-Login → Hook/Abo-Ausnahme
                                                   │     → Origin bei POST/PUT/PATCH/DELETE → Sitzung
                                                   ▼
                         Route in app.py oder web_*.register(app, lay, page)
                                                   │  DB.session(lay) je Aufruf, Schreiben in DB.tx()
                                                   ▼
                         page(): templates.TemplateResponse(…, demo, version, path, logged_in)
                                                   │
                         Antwort + Sicherheits-Header (CSP, nosniff, no-store, DENY, …)
```

Jede Route öffnet eine eigene Verbindung (`DB.session`); synchrone Routen laufen in FastAPIs Thread-Pool. Nach einem
erfolgreichen POST leiten die Seiten mit 303 weiter, ein Neuladen schickt also nichts doppelt.

**Kein JavaScript.** Die Vorlagen enthalten kein `<script>`, `static/` nur `app.css`. Alles läuft über einfache
HTML-Formulare; den CSRF-Schutz übernehmen Origin-Prüfung und SameSite=Strict ([sicherheit-und-zugang](sicherheit-und-zugang.md)).
Die CSP erlaubt trotzdem `script-src 'self'`, es gibt aber keine Skriptdatei.

## Echte Daten und Demo

Welche Art ein Datenordner ist, steht in seiner Markierungsdatei (`kind`: `real` oder `demo`,
[datenordner-und-geheimnisse](datenordner-und-geheimnisse.md)). Unterschiede im Code:

- `real`: Datenbank mit SQLCipher verschlüsselt, Schlüssel im Tresor; `init-data` verweigert sich ohne
  beschreibbaren Tresor.
- `demo`: einfache SQLite-Datei. Mail liest das erfundene Postfach (`mail.py`), Bank die erfundene Bank (`bank.py`
  `_fabrik()`), `samples.load_into()` schreibt nur in Demo-Ordner, die Seiten zeigen ein Demo-Banner (`demo` im
  Seitenkontext).

## Konfiguration

- **Regelkataloge** liegen im Paket unter `cockpit/config/` und werden über `paths.PKG_DIR / "config"` geladen:
  `fristen.yaml` (Fristregeln mit Rechtsquelle), `ki.yaml` (Modellstufen, Preise, Budget je Lauf, Zeichengrenze),
  `ustva.yaml` und `erklaerungen.yaml` (Kennzahlen und Zeilen je Jahr), `markt.yaml` (erlaubte Quellen und Reihen). Sie sind Paketdaten (`pyproject.toml`), keine Einstellungen des Nutzers.
- **Einstellungen** kommen aus Umgebungsvariablen `COCKPIT_*` (Datenordner, Backup-Ziel, erlaubte Hosts,
  lease-desk-Pfad …). `scripts/start-cockpit.ps1` liest sie aus einer env-Datei außerhalb des Repos, bricht bei
  Zeilen ab, die nach Geheimnis aussehen, ruft `check` und dann `serve`. Vorlage: `deploy/cockpit.env.example`.
- **Laufzeit-Einstellungen** des Eigentümers (Postfach, Bankzugänge, „Fristen ab“, „Mieten ab“, KI-Freigabe,
  Kalender-Abo) stehen in der Tabelle `settings` der Datenbank.
- **Geheimnisse** nie in Dateien des Repos, sondern im Tresor ([datenordner-und-geheimnisse](datenordner-und-geheimnisse.md)).

## Außerhalb von `cockpit/`

`tests/` und `.github/workflows/ci.yml` ([tests-und-ci](tests-und-ci.md)), `eval/` (Goldset und Messlauf für den Eingang,
[goldset-und-messung](../funktionen/goldset-und-messung.md)),
`deploy/` (n8n-Compose, env-Vorlage), `scripts/start-cockpit.ps1`, `notes/` (Einrichtungsanleitungen).

## Grenzen und offene Punkte

- Die Markierung `real`/`demo` wird beim Öffnen nicht gegen den Befehl geprüft; siehe
  [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md). Offene Punkte stehen in `docs/backlog.md`.

## Verwandte Seiten

[sicherheit-und-zugang](sicherheit-und-zugang.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [datenbank](datenbank.md) · [backup-und-wiederherstellung](backup-und-wiederherstellung.md) ·
[ablaeufe-und-n8n](ablaeufe-und-n8n.md) · [demo](demo.md) · [tests-und-ci](tests-und-ci.md) · [stammdaten](../funktionen/stammdaten.md)
