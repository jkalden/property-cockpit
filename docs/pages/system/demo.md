---
title: Demo
type: system
status: stabil
updated: 2026-12-25
code: [scripts/check_pii.py, eval/readme_tabelle.py, tests/test_readme.py, cockpit/cli.py, cockpit/samples/__init__.py, cockpit/samples/familie.yaml, cockpit/samples/leasedesk_demo.py, cockpit/samples/kontoauszug_demo.py, cockpit/samples/postfach_demo.py, cockpit/samples/bank_demo.py, cockpit/mail.py, cockpit/bank.py, cockpit/vorschlag.py, tests/test_samples.py]
quellen: []
---

# Demo

## Zweck

`python -m cockpit demo` startet das Cockpit mit einer erfundenen Familie in einem Wegwerfordner, ohne Tresor, ohne
echte Daten und ohne Netz. Es ist die Grundlage der öffentlichen Demo und zeigt jede Funktion mit Beispieldaten.

## Ablauf aus Sicht des Nutzers

1. `python -m cockpit demo [--port N]` (Vorgabe 8041). `COCKPIT_DATA_DIR` muss nicht gesetzt sein.
2. Die Konsole zeigt den Demo-Datenordner, den Pfad eines erfundenen Kontoauszugs zum Ausprobieren des CSV-Imports und
   eine einmalige Passphrase (`secrets.token_urlsafe(12)`).
3. Die App läuft auf `127.0.0.1`; jede Seite trägt das Demo-Banner.

## Was `cmd_demo()` aufbaut

- **Ordner**: `tempfile.mkdtemp(prefix="cockpit-demo-")`, darin `data/` als Datenordner der Art `demo`
  (unverschlüsseltes SQLite, [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md)), und `COCKPIT_DATA_DIR` wird für den Prozess darauf
  gesetzt.
- **lease-desk**: `leasedesk_demo.build()` legt eine erfundene lease-desk-Datenbank `lease-desk-demo.db` an und setzt
  `COCKPIT_LEASEDESK_DB` darauf, damit nie die für echte Daten konfigurierte gelesen wird.
- **Familie**: `samples.load_family()` liest `familie.yaml` („Familie Harmsen (erfunden)“), `load_into()` schreibt
  Personen, Rechtsträger mit Gesellschaftern (etwa die Nordufer Beispiel-Immobilien GmbH), Steuerkonten, Objekte mit
  Einheiten und USt-Option, Parteien, Konten, Verträge, Wertansätze (zwei der drei Objekte; Seeweg bewusst ohne),
  Maßnahmen, erfundene Marktwerte (Quelle „Beispielquelle (erfunden)“, nur in Demo-Ordnern erlaubt), Vorgänge und
  Prüfpunkte. `load_into()` verweigert jeden
  Ordner, der nicht `demo` ist, und jede Datenbank mit vorhandenen Stammdaten.
- **Kontoauszug**: `kontoauszug_demo.build(heute)` erzeugt eine CSV einer erfundenen „Beispielbank“ (Vorspann,
  Kopfzeile, deutsches Zahlenformat, Windows-1252, Saldozeile, IBANs mit Ländercode XX). Sie wird für das Konto
  „Mietkonto Hafenkante“ mit gespeichertem Spaltenprofil importiert, aber **nichts zugeordnet**: die Vorschläge
  warten auf Bestätigung. „Mieten prüfen ab“ steht auf drei Monate zurück, passend zum Auszug.
- **Postfach**: Ein Postfach `postfach.example` wird eingetragen. In einem Demo-Ordner liest `mail.abrufen()` immer
  `postfach_demo.demo_postfach()`, ein Objekt, das wie `imaplib` antwortet, jeden Befehl mitschreibt und nie das Netz
  benutzt. Die gelesenen Mails laufen gleich durch `vorschlag.verarbeiten(…, llm=None)`, also nur Regeln, kein Modell.
- **Bank**: Ein Zugang `beispielbank` (BLZ `00000000`, Server unter `.example`). In Demo-Ordnern nimmt `bank.py`
  `samples.bank_demo.ablauf` statt FinTS und die PIN `demo-pin`; die erfundene Bank verlangt beim ersten Abruf eine
  Freigabe in der (erfundenen) Banking-App.
- Protokoll: `init_data` und `demo_family` (Name der Familie, Zahl der Personen und Objekte).

Weil Postfach und Bankzugang eingetragen sind, sind in der Demo alle fünf Abläufe aktiv ([ablaeufe-und-n8n](ablaeufe-und-n8n.md)).

## Kein Netz

- Server nur auf Loopback (`_serve(port, "127.0.0.1")`).
- Mail und Bank verzweigen über `lay.kind == "demo"` auf die erfundenen Gegenstellen.
- Ein Modell wird nur mit KI-Freigabe (`settings.ki_freigabe`) und API-Schlüssel benutzt (`vorschlag.llm_fuer()`);
  die Demo setzt keine Freigabe.
- Alle Adressen enden auf `.example`, Postleitzahlen beginnen mit 00, IBANs mit XX.

## Öffentliche Demo (Export, M6b)

Das öffentliche Repo `property-cockpit` entsteht aus diesem Repo, nie umgekehrt:

- `DEMO_ALLOWLIST.txt` (privat) nennt, was öffentlich wird: App, Tests, Messung, Doku, Notizen mit Quellen,
  Bereitstellung, README, Lizenz, CI, Namens-Scan. Nur Dateien, die git verfolgt, kommen in Frage; nie PLAN.md,
  Zeiterfassung, die Allow-List, das Export-Skript, `.env`-Dateien, Datenbanken.
- `scripts/export_demo.py` (privat): `--out` kopiert in einen neuen Ordner außerhalb dieses Repos, legt git an und
  setzt den Autor (nur eine GitHub-noreply-Adresse), committet aber **nicht** (Freigabe F13); `--commit` macht den
  ersten Commit, `--sync` spätere Exporte als weitere Commits. Vor jedem Commit muss `scripts/check_pii.py` über den
  Export sauber sein, mit der privaten Verbotsliste aus `COCKPIT_DENYLIST` (außerhalb jedes Repos; echte Namen,
  Anschriften, Orte, Firmen). Das Skript pusht nie. Das Repo ist seit dem 24.12.2026 öffentlich; jeder Push braucht
  die Freigabe des Eigentümers.
- Was in einer Markdown-Datei zwischen den HTML-Kommentaren `privat` und `/privat` steht, schneidet das Export-Skript
  heraus (`inhalt()`); eine Markierung ohne Gegenstück bricht den Export ab. Betriebsdetails des Eigentümers in
  [backlog](../../backlog.md) und [log](../../log.md) stehen in solchen Blöcken.
- GitHub zeigt Wiki-Links nur als Text. Der Export schreibt sie in `docs/` deshalb als Markdown-Links
  (`_links()`); ein Link auf eine nicht exportierte Seite bricht ihn ab.
- `scripts/check_pii.py` (öffentlich): Mail-Adressen außerhalb `.example` und Co., IBANs mit gültiger Prüfziffer,
  Telefonnummern (Aktenzeichen mit mehreren Schrägstrichen ausgenommen), Treffer der Verbotsliste nur als Nummer
  des Eintrags.
- Die Messtabelle in der README schreibt `python -m eval.readme_tabelle` aus `eval/results/`;
  `tests/test_readme.py` schlägt fehl, wenn sie abweicht.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

- Die drei Bildschirmfotos der README (`docs/screenshots/`) sind von Hand aus der Demo aufgenommen (25.12.2026,
  Überblick nach „Alle bestätigen“); ändert sich die Oberfläche, müssen sie neu gemacht werden.
- Der Wegwerfordner wird nach dem Beenden nicht gelöscht; er bleibt im System-Temp liegen.
- Die Demo läuft ohne Modell (`llm=None`): Die Mails des Demo-Postfachs und alles Hochgeladene werden Prüfkarten
  („KI ist aus“).
- Kein n8n stößt die Abläufe der Demo an; die Startseite meldet sie deshalb zu Recht als überfällig, auch auf dem
  Bildschirmfoto.
- `cmd_demo()` ist nicht durch einen eigenen Test abgedeckt; die Bausteine (Familie, lease-desk-Demo, Kontoauszug,
  Postfach, Bank) werden einzeln getestet.

## Tests

- `tests/test_samples.py`: Anteile der Familie gehen auf, alles sichtbar erfunden.
- `tests/test_stammdaten.py`: `test_demo_family_shares`, `test_demo_loader_only_for_demo`.
- `tests/test_mail.py`: `test_a_demo_folder_reads_its_own_invented_mailbox`.
- `tests/test_bank.py`: `test_demo_bank_in_the_app`.
- `tests/test_export_demo.py` (privat, nicht exportiert): nur Allow-List und getrackte Dateien, `--out` ohne Commit,
  ein Treffer der Verbotsliste blockiert den Commit, kein Remote.
- `tests/test_readme.py`: Messtabelle passt zu den Ergebnisdateien; der Namens-Scan findet, was er soll.

## Verwandte Seiten

[architektur](architektur.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [ablaeufe-und-n8n](ablaeufe-und-n8n.md) · [stammdaten](../funktionen/stammdaten.md) · [tests-und-ci](tests-und-ci.md)
