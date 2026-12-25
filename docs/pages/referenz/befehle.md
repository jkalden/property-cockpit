---
title: Befehle
type: referenz
status: stabil
updated: 2026-12-25
code: [cockpit/cli.py, cockpit/__main__.py, pyproject.toml, scripts/start-cockpit.ps1, eval/run_inbox.py, eval/goldset_lock.py, tests/test_cli.py]
quellen: []
---

# Befehle

Aufruf als `python -m cockpit <befehl>` oder, nach `pip install -e .`, als `cockpit <befehl>`. `--version` zeigt die
Version. Jeder Befehl, der Daten berührt, liest `COCKPIT_DATA_DIR` und prüft den Ordner
([datenordner-und-geheimnisse](../system/datenordner-und-geheimnisse.md)). Fehler mit Datenordner, Datenbank oder Backup enden mit Code 2. Geheimnisse
werden verdeckt abgefragt (getpass), zweimal, mit Mindestlänge.

## Befehle in `cockpit/cli.py`

| Befehl | Argumente | Zweck |
|---|---|---|
| `init-data` | `PATH [--demo]` | Neuen, leeren Datenordner anlegen; echt: verschlüsselte Datenbank, Schlüssel in den Tresor (ohne Tresor Abbruch). |
| `set-passphrase` | – | Passphrase für die Web-Anmeldung setzen (mindestens 12 Zeichen). |
| `set-secret` | `NAME` | Geheimnis in den Tresor: `backup_passphrase` (mind. 16), `webhook_secret` (32), `anthropic_api_key` (20), `imap_password` (6), `fints_produkt_id` (10). Nicht, wenn es aus Umgebung oder Datei kommt. |
| `secrets` | – | Je Geheimnis Quelle und ob gesetzt, nie der Wert. |
| `check` | – | Selbsttest als JSON: Ordner, Git-Prüfung, Keyring, Schema, Integrität, Verschlüsselung, Passphrase; Exit 1 bei Fehler. |
| `serve` | `[--port 8040] [--host 127.0.0.1]` | Web-App starten; andere Hosts als Loopback werden abgelehnt. |
| `backup` | `[--to DIR]` | Ein verschlüsseltes Backup nach DIR oder `COCKPIT_BACKUP_DIR` ([backup-und-wiederherstellung](../system/backup-und-wiederherstellung.md)). |
| `restore` | `FILE TARGET [--install-key \| --schluessel-an-pipe]` | In einen leeren Ordner wiederherstellen und prüfen; `--install-key` legt den Datenbankschlüssel in den Tresor, `--schluessel-an-pipe` gibt ihn in eine Pipe (Server, nie auf den Bildschirm). |
| `pruefpunkte-import` | `FILE` | Offene Fragen aus einer privaten YAML-Liste (`kuerzel`, `frage`, `blockiert`, `antwort`, `erledigt`); `erledigt: true` schließt den Punkt mit Antwort und Datum wie in der App; Datei in einem Repo wird abgelehnt, vorhandene Kürzel übersprungen. |
| `ki-freigabe` | `[--erteilen \| --entziehen]` | Freigabe F7 zeigen, erteilen (nur mit API-Schlüssel) oder entziehen ([ki-stufen-und-kosten](../funktionen/ki-stufen-und-kosten.md)). |
| `mail-einrichten` | `--user ADRESSE --host SERVER [--port 993] [--ordner INBOX] [--ab JJJJ-MM-TT]` | Postfach eintragen; erinnert an `set-secret imap_password` ([mail-eingang](../funktionen/mail-eingang.md)). |
| `mail-abruf` | – | Einen Mail-Lauf jetzt ausführen (wie der Job `mail`). |
| `bank-einrichten` | `NAME --blz --server --benutzer [--kunde] [--tan-verfahren] [--tan-medium] [--bank] [--ohne-pin]` | Bankzugang eintragen, PIN verdeckt in den Tresor (`bank_pin-NAME`) ([bank-fints](../funktionen/bank-fints.md)). |
| `bank-abruf` | `NAME` | Ein Abruf am Terminal; wartet auf die Freigabe in der Banking-App oder fragt eine TAN ab. |
| `demo` | `[--port 8041]` | Erfundene Familie in einem Wegwerf-Ordner mit Demo-Kontoauszug, -Postfach und -Bank; druckt eine Einmal-Passphrase und startet die App. |

## Weitere Aufrufe im Repo

| Aufruf | Zweck |
|---|---|
| `python -m eval.run_inbox --llm oracle\|replay\|record [--split test\|dev\|all] [--max-usd 0.5] [--speichern]` | Messung des Eingangs am Goldset; `--max-usd` deckelt den ganzen Lauf; gespeichert wird nur `record`, ein kostenloser Lauf nur mit `--speichern` ([goldset-und-messung](../funktionen/goldset-und-messung.md)). |
| `python -m eval.goldset_lock` | Goldset neu sperren; nur mit Begründung im Commit. |
| `python -m pytest -q` | Alle Tests, ohne Netz und ohne Schlüssel ([tests-und-ci](../system/tests-und-ci.md)). |

## `scripts/start-cockpit.ps1`

Startet das Cockpit auf dem Windows-Rechner:

```
powershell -ExecutionPolicy Bypass -File scripts\start-cockpit.ps1 -EnvFile <Datei> [-Port 8040]
```

- Liest Einstellungen aus einer Env-Datei außerhalb des Repos (Vorlage `deploy/cockpit.env.example`). Fehlt die Datei,
  Hinweis auf das Datenlaufwerk, Exit 2.
- Nur Zeilen `COCKPIT_…=…`; eine Variable, die wie ein Geheimnis heißt (`PASSPHRASE`, `SECRET`, `_KEY`, `TOKEN`,
  `PASSWORD`, `PIN` am Ende, außer `…_FILE`), bricht den Start ab.
- Prüft, dass `COCKPIT_DATA_DIR` erreichbar ist, führt `check` aus (bei Fehler Abbruch) und startet `serve` mit dem
  Python aus `.venv`.

## Verwandte Seiten

[grundregeln](grundregeln.md) · [ki-stufen-und-kosten](../funktionen/ki-stufen-und-kosten.md) · [mail-eingang](../funktionen/mail-eingang.md) · [checkliste-neue-funktion](checkliste-neue-funktion.md)
