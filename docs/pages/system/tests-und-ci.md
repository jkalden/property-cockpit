---
title: Tests und CI
type: system
status: stabil
updated: 2026-12-25
code: [tests/conftest.py, tests/test_guards.py, .github/workflows/ci.yml, pyproject.toml]
quellen: []
---

# Tests und CI

## Zweck

Die Tests sichern das Verhalten jeder Funktion und dazu „Leitplanken“: Regeln, die der Quelltext selbst nie brechen
darf (nichts senden, nichts zahlen, keine echten Daten im Repo). CI lässt Lint, Geheimnis-Scan und Tests bei jedem
Push laufen.

## Abschottung (`tests/conftest.py`)

Die Fixture `keyring_store` gilt automatisch für jeden Test:

- **Falscher Tresor**: ein Modul `keyring` im Speicher (`sys.modules`), der echte Tresor wird nie berührt.
- **Umgebung leer**: alle `COCKPIT_*`-Variablen von außen werden entfernt; gesetzt wird nur
  `COCKPIT_ALLOWED_HOSTS=testserver,cockpit.tailnet.example`.
- **Kein Netz**: `socket.connect`, `connect_ex` und `getaddrinfo` werfen `NetworkBlocked` für alles außer Loopback.

Weitere Fixtures: `real` und `demo` (frischer, migrierter Datenordner unter `tmp_path`, echter mit Schlüssel im falschen
Tresor, als `COCKPIT_DATA_DIR` gesetzt) und `client` (angemeldeter `TestClient` auf echten Daten). Konstanten `PASS`
und `ORIGIN` für Login und Origin-Header.

## Testdateien

| Datei | sichert |
|---|---|
| `test_app.py` | Host-Prüfung, Login, Sperre, Origin, Sicherheits-Header, Tailscale-Login ([sicherheit-und-zugang](sicherheit-und-zugang.md)) |
| `test_backup.py` | Backup/Restore verschlüsselt, vollständig, geprüft, an unsicheren Orten verweigert |
| `test_bank.py` | Bankabruf nur lesend, TAN-Schritt im Speicher, keine Doppelungen mit CSV, nichts Geheimes gespeichert |
| `test_buecher.py` | Buchungen nur aus bestätigten Quellen, keine automatische Vorsteueraufteilung, UStVA-Entwurf nachvollziehbar |
| `test_cli.py` | Kommandozeile Ende zu Ende auf Wegwerfordnern (`getpass` ersetzt) |
| `test_db.py` | Verschlüsselung, Schlüssel, Protokoll nur anhängbar, Migrationen ([datenbank](datenbank.md)) |
| `test_docs.py` | Doku nach `docs/CLAUDE.md`: Kopf jeder Seite, eindeutige Namen, Links lösen auf, Index vollständig, Log-Format |
| `test_eingang.py` | Eingang: Aufnahme, Schwärzung, Injektionsregel, Stufen, Prüfungen im Code, Kosten, Karten, Seiten |
| `test_erklaerungen.py` | Arbeitsblätter der Jahreserklärungen: nur bestätigte Buchungen, Wertungen als Angabe des Eigentümers, Verteilung |
| `test_eval_inbox.py` | der Messlauf in `eval/` verliert nichts und lässt sich nicht täuschen |
| `test_frage.py` | Frag Claude und Überblick: nur lesende Werkzeuge, Zahlen ohne Beleg werden abgelehnt |
| `test_fristen.py` | Fristen, Feiertage, Kalender und Abo, Abläufe, Hook ([ablaeufe-und-n8n](ablaeufe-und-n8n.md)) |
| `test_goldset.py` | Goldset in `eval/goldset/` ist gesperrt und in sich stimmig |
| `test_guards.py` | Leitplanken, siehe unten |
| `test_jahr_person.py` | Einkünfte je Person, Import aus mail-to-ledger, Exportpaket |
| `test_mail.py` | IMAP nur lesend, unbekannte Absender nur Kopfzeile, Demo-Postfach |
| `test_markt.py` | Marktdaten nur aus erlaubten Quellen, signierte Lieferung, Tagesübersicht ohne Namen und Beträge |
| `test_mieten.py` | Mietkontrolle: Soll, CSV-Import ohne geratenes Format, Vorschläge, Bestätigung, Seiten |
| `test_n8n_workflows.py` | Workflow-Dateien erzeugt, ohne Geheimnis, passend zur App |
| `test_objektwerte.py` | Wertansätze, Rendite, Instandhaltung, Laufzeiten, Maßnahmen, Personen |
| `test_paths.py` | Datenordner nie im Repo, nie ohne Markierung ([datenordner-und-geheimnisse](datenordner-und-geheimnisse.md)) |
| `test_readme.py` | Messtabelle der README passt zu den Ergebnisdateien; Namens-Scan |
| `test_samples.py` | erfundene Familie stimmig und sichtbar erfunden ([demo](demo.md)) |
| `test_secretstore.py` | Reihenfolge Umgebung → Datei → Tresor, kein Wert in Log oder Ausgabe |
| `test_server_dateien.py` | Server-Dateien: Geheimnisse nur als Credentials, App auf Loopback |
| `test_stammdaten.py` | Stammdaten, Beteiligungen mit Gültigkeit, Anteile, Hinweise ([stammdaten](../funktionen/stammdaten.md)) |
| `test_vertraege.py` | Verträge, lease-desk nur lesend, datierte Bedingungen, Übernahme mit Zitat |
| `test_web_stammdaten.py` | Stammdaten-Seiten über einfache Formular-POSTs |

## Leitplanken (`tests/test_guards.py`)

Geprüft wird der Quelltext unter `cockpit/` (Docstrings und Kommentare ausgenommen) bzw. das ganze Repo:

1. Kein Import von `smtplib`, `imaplib`, `poplib`, `ftplib`, `telnetlib`, `subprocess`, `webbrowser`, `fints`,
   `requests`, `urllib.request`, `http.client`, `httpx`, `socket`, `anthropic`, `importlib`; Ausnahmen je Zweck eine
   Datei: `anthropic` in `ki.py` und `ki_frage.py`, `imaplib` in `mail.py`, `fints` in `bank_fints.py`.
2. Mail liest nur: keine schreibenden IMAP-Befehle, auf dem IMAP-Objekt nur `login`, `select`, `uid`, `response`,
   `logout`, kein Senden, nur `BODY.PEEK`, `readonly=True`; nirgends `smtplib`.
3. Bank zahlt nie: keine Zahlungs-, Lastschrift- oder Dauerauftragsnamen im Quelltext; `bank_fints.py` ruft auf dem
   Client nur eine feste Liste lesender Methoden und der TAN-Verfahrenswahl.
4. Modelle, die Dokumente lesen, bekommen keine Werkzeuge (`tools`, `tool_choice`, `mcp_servers` fehlen in `ki.py`);
   Frag Claude bekommt nur die sechs lesenden.
5. Keine Prozesse und kein dynamischer Code (`os.system`, `Popen`, `startfile`, `ShellExecute`, `__import__`,
   `exec(`, `eval(`).
6. `keyring` nur in `secretstore.py`.
7. `sqlcipher` nur in `db.py`.
8. lease-desk-Leser schreibt nie (kein INSERT/UPDATE/DELETE/DDL/ATTACH/VACUUM, kein Commit, `mode=ro`).
9. Keine Laufwerksbuchstaben-Pfade und keine Registry im Paket.
10. Server bindet nur an Loopback (`cli._serve()` mit `0.0.0.0` bricht ab).
11. Keine Mail-Adresse außerhalb von `.example` (und zwei Ausnahmen) im ganzen Repo, auch in `docs/`.
12. Keine IBAN und keine Steuernummer im ganzen Repo; `PLAN.md` und `Zeiterfassung*` sind ausgenommen (privat, nie im öffentlichen Repo).
13. Tests erreichen das Netz nicht.

## CI (`.github/workflows/ci.yml`)

Bei jedem Push und Pull Request, Rechte nur `contents: read`:

- `lint`: Ubuntu, Python 3.14, `ruff check .` (Regeln E, F, W, I, B laut `pyproject.toml`).
- `secrets-scan`: volle Historie (`fetch-depth: 0`), gitleaks 8.30.1 als Release-Archiv, `gitleaks git --redact`;
  danach `scripts/check_pii.py` (Mail-Adressen außerhalb reservierter Domains, IBANs mit gültiger Prüfziffer,
  Telefonnummern; in CI ohne private Verbotsliste) ([demo](demo.md)).
- `test`: Matrix Ubuntu/3.12, Ubuntu/3.14, Windows/3.14, `fail-fast: false`; `pip install -e ".[test]"`, dann
  `python -m pytest -q`.

## Lokal ausführen

```powershell
pip install -e ".[test]"
python -m pytest -q
ruff check .
```

`pyproject.toml` setzt `testpaths = ["tests"]`, `pythonpath = [".", "tests"]` und schaltet den pytest-Cache ab.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

## Verwandte Seiten

[architektur](architektur.md) · [sicherheit-und-zugang](sicherheit-und-zugang.md) · [datenbank](datenbank.md) · [demo](demo.md)
