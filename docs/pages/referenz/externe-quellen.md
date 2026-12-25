---
title: Externe Quellen
type: referenz
status: stabil
updated: 2026-12-25
code: [notes/marktdaten.md, cockpit/config/markt.yaml, deploy/n8n/workflows_bauen.py, notes/ustva-und-e-rechnung.md, cockpit/bank_fints.py, cockpit/config/ki.yaml, cockpit/config/ustva.yaml, cockpit/config/fristen.yaml, cockpit/feiertage.py, cockpit/app.py, cockpit/ki.py, pyproject.toml, notes/tailscale.md, deploy/n8n/.env.example, .github/workflows/ci.yml]
quellen: [fints.org/de/hersteller/produktregistrierung, tailscale.com/kb/1312/serve, tailscale.com/kb/1242/tailscale-serve, tailscale.com/kb/1153/enabling-https, bundesfinanzministerium.de]
---

# Externe Quellen

Jede Quelle, auf die sich der Code stützt, mit Lesedatum und Bezeichnung so, wie sie im Repo stehen. Was hier fehlt,
ist im Repo nicht belegt; Quellen aus dem privaten Plan sind bewusst nicht übernommen.

## Mit Lesedatum

| Quelle | Bezeichnung und Datum im Repo | Wofür | Fundstelle |
|---|---|---|---|
| FinTS-Produktregistrierung | `fints.org/de/hersteller/produktregistrierung` und FAQ (FAQ-Stand 28.06.2023), „gelesen am 02.12.2026“ | Registrierung der Produkt-ID, Bearbeitungszeit, kostenfrei; Formular selbst nicht heruntergeladen | `notes/fints-registrierung.md` (nicht im öffentlichen Repo) |
| python-fints und mt-940 | „Checked against the installed python-fints 5.0.1 and mt-940 5.1.3 (02.12.2026)“ | Konstruktor, TAN-Verfahren, Feldnamen (`entry_date` = Buchungstag, Vorzeichen) | Docstring `cockpit/bank_fints.py`, `notes/fints-registrierung.md` (nicht im öffentlichen Repo) |
| Tailscale Serve und HTTPS | `tailscale.com/kb/1312/serve`, `/kb/1242/tailscale-serve`, `/kb/1153/enabling-https`, „gelesen am 02.12.2026“ | Serve nur ins Tailnet, Zertifikat, Header `Tailscale-User-Login` | `notes/tailscale.md`; `cockpit/app.py` zitiert `/kb/1312/serve` ohne Datum |
| BMF, Vordruckmuster UStVA | „BMF-Schreiben vom 29.12.2025, Vordruckmuster USt 1 A 2026 (bundesfinanzministerium.de, gelesen am 02.12.2026)“; Kommentar zu „USt 1 E 2026, Zeilen 13-16“ | Kennzahlen 2026 und Rundung ([ustva](../funktionen/ustva.md)) | `cockpit/config/ustva.yaml` |
| BMF, E-Rechnung; ELSTER-Upload | BMF-Schreiben 15.10.2025 und 15.10.2026, §§ 14, 19, 27 UStG, BMF-FAQ (Stand 30.11.2026), ELSTER-Hilfe zum UStVA-Upload und Entwicklerbereich, „gelesen am 02.12.2026“, mit [B]/[S]-Kennzeichnung | Prüfpunkt E-Rechnung; Grund für „kein XML-Export“ ([ustva](../funktionen/ustva.md)) | `notes/ustva-und-e-rechnung.md` |
| BMF, Vordruckmuster USt 2 A; Anlage V 2025; ESt 1 B/FE-V | Schreiben 09.12.2024 (USt 2 A 2025, gelesen in unveränderter Kopie) und 29.12.2025 (USt 2 A 2026); Anlage V 2025 und Anleitung Feststellung 2025 als amtliche Vordrucke in Kopie; ELSTER-Hilfe Feststellung 2025; H 11 EStH 2025 | Kennzahlen der Jahreserklärungen ([jahreserklaerungen](../funktionen/jahreserklaerungen.md)) | `cockpit/config/erklaerungen.yaml` |
| Destatis GENESIS, Bundesbank, Transparenzportal Hamburg, Portal-AGB | Handbuch GENESIS-Webservices 5.1, Bundesbank-API und Nutzungsbedingungen, CKAN Hamburg, AGB ImmoScout24 und Kleinanzeigen, „gelesen am 03.12.2026“; Bundesbank-Probe selbst abgerufen | Katalog, Parser, Lizenzvermerke, Verbote ([markt](../funktionen/markt.md)) | `notes/marktdaten.md`, `cockpit/config/markt.yaml` |
| Server: netcup, Hetzner, IONOS; systemd-creds; Tailscale unter Linux; uv, sqlcipher3, keyring | Preis- und Hilfeseiten der Anbieter, systemd-Manpages, Tailscale-KB 1031/1077/1082/1193/1312, PyPI, „gelesen am 03.12.2026“ | Anbietervorschlag, Geheimnis-Ablage, Firewall, Python auf dem Server ([server](../system/server.md)) | `notes/server.md` |
| Minijob-Zentrale, SGB IV, DEÜV, EStG | §§ 23, 28a, 28f SGB IV, § 10 DEÜV, §§ 40a, 41a EStG, Fälligkeitstabellen der Minijob-Zentrale und der AOK, „gelesen am 15.12.2026“ | Minijob-Termine ([fristen-und-kalender](../funktionen/fristen-und-kalender.md)) | `notes/minijob.md`, `cockpit/config/fristen.yaml` |
| n8n 3.4.3 | Releases, Breaking Changes 2.0/3.0, Quelltext der Knoten Schedule Trigger, HTTP Request, Crypto, Code; Doku zu `$env` und Task-Runnern, „read on 2026-12-03“ | Workflow-Dateien, Compose ohne `$env` ([ablaeufe-und-n8n](../system/ablaeufe-und-n8n.md)) | `notes/marktdaten.md`, `deploy/n8n/workflows_bauen.py` |
| Anthropic, Modelle und Preise | „as published on 2026-11-03 (claude-api skill, Current Models)“ | Modellnamen und Preise je Stufe ([ki-stufen-und-kosten](../funktionen/ki-stufen-und-kosten.md)) | `cockpit/config/ki.yaml` |

## Ohne Lesedatum

| Quelle | Bezeichnung im Repo | Fundstelle |
|---|---|---|
| Anthropic SDK | Abhängigkeit `anthropic>=2.16`; Beta-Kennung `server-side-fallback-2026-07-01` ohne Quellenangabe | `pyproject.toml`, `cockpit/ki.py` |
| Anthropic, Datenverarbeitung | „Read Anthropic's data processing terms first“, ohne Link | Docstring `cli.cmd_ki_freigabe` |
| python-fints | `fints>=5.0.1,<6`, Lizenz LGPL-3.0 | `pyproject.toml` |
| Gesetze für Fristen | § 18 Abs. 1 UStG, § 108 Abs. 3 AO, §§ 46–48 UStDV, § 149 Abs. 2 AO, § 325 Abs. 1a HGB | `cockpit/config/fristen.yaml` ([fristen-und-kalender](../funktionen/fristen-und-kalender.md)) |
| Feiertage | Bundesrecht und Einigungsvertrag (3. Oktober); Reformationstag in HH, NI, SH seit 2018; Osterformel nach Meeus/Jones/Butcher | Docstring `cockpit/feiertage.py` |
| gitleaks | Release v8.30.1 von GitHub, im CI geladen | `.github/workflows/ci.yml` |
| lease-desk, mail-to-ledger | eigene Projekte; Teile übernommen (Geheimnisse, Login, Backup-Format, Schwärzmuster) | Docstrings in `leasedesk.py`, `secretstore.py`, `auth.py`, `backup.py`, `eingang.py` |

## Nicht im Repo belegt

- **Fallback bei Ablehnung** und die `output_config`-Parameter der Anthropic-API: im Code benutzt, Quelle fehlt.

Siehe [backlog.md](../../backlog.md).

## Verwandte Seiten

[grundregeln](grundregeln.md) (Regel 9) · [mail-eingang](../funktionen/mail-eingang.md) · [ki-stufen-und-kosten](../funktionen/ki-stufen-und-kosten.md) · [ustva](../funktionen/ustva.md) · [bank-fints](../funktionen/bank-fints.md)
