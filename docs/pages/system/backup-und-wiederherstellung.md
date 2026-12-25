---
title: Backup und Wiederherstellung
type: system
status: stabil
updated: 2026-12-25
code: [cockpit/backup.py, cockpit/cli.py, cockpit/jobs.py, tests/test_backup.py, tests/test_cli.py]
quellen: []
---

# Backup und Wiederherstellung

## Zweck

Ein Backup ist eine einzige verschlüsselte Datei, die mit der Backup-Passphrase allein auf einem neuen Rechner Datenbank,
Dokumente und Login wiederherstellt (PINs, Passwörter und API-Schlüssel nicht, siehe unten). Die Wiederherstellung prüft sich selbst; eine „Probe“ ist deshalb jederzeit gefahrlos möglich.

## Ablauf aus Sicht des Eigentümers

1. Einmalig `python -m cockpit set-secret backup_passphrase` (mindestens 16 Zeichen). Die CLI erinnert daran, sie auf
   Papier getrennt vom Rechner aufzubewahren.
2. `python -m cockpit backup [--to ORDNER]` (ohne `--to` gilt `COCKPIT_BACKUP_DIR`) oder täglich der Ablauf
   `backup` ([ablaeufe-und-n8n](ablaeufe-und-n8n.md)). Die Betrieb-Seite zeigt das letzte Backup.
3. Probe oder Ernstfall: `python -m cockpit restore DATEI ZIELORDNER [--install-key]`. Die Passphrase kommt aus dem
   Tresor oder wird verdeckt abgefragt. Ausgabe: Bericht als JSON.
4. Die Einrichtung des verschlüsselten Laufwerks und den Prüfschritt (Backup, Restore in einen Probeordner, Probe
   löschen) beschreibt `notes/laufwerk-einrichten.md` (nicht im öffentlichen Repo).

## Format (`backup.py`)

- Datei `cockpit-<JJJJMMTTThhmmssZ>.pcb`; geschrieben als `.part`, dann umbenannt.
- Inhalt vor der Verschlüsselung: ein tar-Archiv mit
  - `manifest.json` (Format 1, Zeit, `kind`, `data_id`, `db_encrypted`, SHA-256 jeder anderen Datei),
  - `cockpit.db` als konsistenter Schnappschuss über die SQLite-Backup-API (bei echten Daten weiter
    SQLCipher-verschlüsselt),
  - `cockpit-data.json`, `auth.json` (falls vorhanden) und alles unter `dokumente/`,
  - `db_key` bei echten Daten: der Datenbankschlüssel, nur innerhalb des verschlüsselten Archivs.
- Nicht enthalten: `tmp/` und alle anderen Geheimnisse (Backup-Passphrase, PINs, API-Schlüssel, Webhook-Geheimnis);
  sie müssen auf einem neuen Rechner neu gesetzt werden.
- **Verschlüsselung**: AES-256-GCM, Schlüssel per scrypt (n=2^15, r=8, p=1) aus der Passphrase. Kopf: `PCB1`,
  16 Byte Salz, n/r/p, 8 Byte Nonce-Präfix. Danach Blöcke zu 4 MiB, je mit Länge; die Nonce ist Präfix plus
  Blocknummer, beim letzten Block mit gesetztem Höchstbit, `PCB1` als zusätzliche Daten. Ein abgeschnittenes,
  umsortiertes oder verlängertes Backup schlägt fehl („cut short“, „data after the last chunk“, „wrong passphrase or
  a damaged backup“).
- Das unverschlüsselte tar entsteht in `tmp/backup-<Zeit>/` im Datenordner (auf dem verschlüsselten Laufwerk), nie im
  System-Temp, und wird im `finally` gelöscht.

## Regeln im Code

- `create()` verweigert ein Ziel in einem Git-Repo, ein Ziel innerhalb des Datenordners und einen Datenordner im Repo.
- `passphrase()` verlangt eine Backup-Passphrase im Tresor mit mindestens 16 Zeichen (`MIN_PASSPHRASE`).
- Jedes Backup schreibt `backup` ins Protokoll (Dateiname, Größe, Dateizahl).
- `restore()`:
  1. Ziel nicht in einem Repo und leer (oder neu);
  2. entschlüsseln, dann jede Datei außer Manifest und `db_key` nur, wenn sie im Manifest steht (sonst
     „unexpected member“), entpackt mit `filter="data"`;
  3. SHA-256 jeder Datei gegen das Manifest;
  4. verschlüsselte Datenbank ohne `db_key` → Fehler;
  5. Markierung prüfen (`layout_of()`), Datenbank mit dem Schlüssel aus dem Archiv öffnen, `PRAGMA integrity_check`
     muss `ok` sein, Protokolleinträge zählen;
  6. der Schlüssel wird **nicht** auf die Platte geschrieben. Nur mit `--install-key` kommt er in den Tresor, und nur,
     wenn dort nicht schon ein anderer Schlüssel für dieselbe `data_id` liegt. Auf einem Server ohne Tresor schreibt
     `--schluessel-an-pipe` ihn in die Standardausgabe, damit eine Pipe ihn direkt an
     `systemd-creds encrypt` gibt; ist die Ausgabe ein Terminal, verweigert der Befehl, und der Bericht geht dann
     auf die Fehlerausgabe ([server](server.md)).
- Fehler (`BackupError`, `BadBackup`) beenden die CLI mit Code 2.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

- Ohne `--install-key` lässt sich ein wiederhergestellter echter Ordner auf einem neuen Rechner nicht öffnen, weil der
  Schlüssel nirgends abgelegt wird (gewollt; der Bericht zeigt `key_installed`).
- Es gibt keine Aufbewahrungsregel: alte `.pcb`-Dateien werden nicht entfernt.
- Der Ablauf `backup` braucht `COCKPIT_BACKUP_DIR`; ohne die Variable scheitert jeder Lauf und wird nach 36 Stunden
  als überfällig gemeldet.

## Tests

- `tests/test_backup.py`: Rundreise echte Daten und Demo, Protokolleintrag und keine unverschlüsselten Kopien, falsche Passphrase,
  abgeschnittenes Backup, nur in leere Ordner, nie in ein Repo, nicht in den Datenordner, `--install-key`
  überschreibt nie, Passphrase-Regeln.
- `tests/test_cli.py`: `set-secret`, `backup`, `restore` von Ende zu Ende; `backup` ohne Ziel.

## Verwandte Seiten

[datenbank](datenbank.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [ablaeufe-und-n8n](ablaeufe-und-n8n.md) · [architektur](architektur.md)
