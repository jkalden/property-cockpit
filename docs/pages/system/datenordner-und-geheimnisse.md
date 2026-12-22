---
title: Datenordner und Geheimnisse
type: system
status: stabil
updated: 2026-12-03
code: [cockpit/paths.py, cockpit/secretstore.py, cockpit/cli.py, cockpit/db.py, tests/test_paths.py, tests/test_secretstore.py, tests/test_cli.py]
quellen: [notes/laufwerk-einrichten.md]
---

# Datenordner und Geheimnisse

## Zweck

Echte Daten liegen in genau einem Ordner außerhalb jedes Git-Repos, Geheimnisse liegen nie in einer Datei des Repos
oder in der Datenbank. Beides ist untrennbar, weil der Datenbankschlüssel an die Kennung des Datenordners gebunden ist;
deshalb eine Seite.

## Datenordner (`paths.py`)

- **`COCKPIT_DATA_DIR`** benennt den Ordner. Es gibt absichtlich keinen Vorgabewert (ein `./data` läge im Repo);
  fehlt die Variable, bricht jeder Datenbefehl mit `DataDirError` ab.
- **Git-Sperre** (`inside_git_repo()`, `_refuse_repo()`): Liegt der Ordner oder einer seiner Elternordner neben einem
  `.git`, wird verweigert, bei `init-data` und bei jedem späteren Öffnen (`layout_of()`), also auch, wenn ein Ordner
  nachträglich in ein Repo gerät. Dieselbe Prüfung gilt für Backup-Ziel, Wiederherstellungsziel und die Datei von
  `pruefpunkte-import`.
- **Markierungsdatei** `cockpit-data.json`, geschrieben von `init_data_dir()`:
  `{"format": 1, "kind": "real"|"demo", "data_id": <16 Hex-Zeichen>, "created": <UTC>}`. Ohne gültige Markierung
  (Art unbekannt oder keine `data_id`) gilt der Ordner nicht als Datenordner.
- `init-data` legt nur neue oder leere Ordner an.
- **Aufbau** (`Layout`):

```
<COCKPIT_DATA_DIR>/
  cockpit-data.json   Markierung (Art, Kennung)
  cockpit.db          Datenbank (+ -wal, -shm im Betrieb)
  auth.json           scrypt-Hash der Login-Passphrase
  dokumente/          Dateien aus Eingang und Mail, als <Jahr>/<sha256>.<Endung>
  tmp/                Arbeitsdateien (CSV vor Bestätigung, Backup-Archiv vor Verschlüsselung)
```

Für echte Daten sieht `notes/laufwerk-einrichten.md` (nicht im öffentlichen Repo) ein eigenes, mit BitLocker verschlüsseltes virtuelles Laufwerk
vor; ist es nicht entsperrt, fehlt die Markierung und das Cockpit startet nicht.

## Geheimnisse (`secretstore.py`)

Reihenfolge in `get()`:

1. `COCKPIT_<NAME>` gesetzt und nicht leer → dieser Wert;
2. `COCKPIT_<NAME>_FILE` gesetzt → Inhalt der Datei (ohne Zeilenende). Fehlt die Datei, gibt es **nichts**, es wird
   nicht weiter zum Tresor gegangen;
3. OS-Tresor über `keyring` (Windows: Anmeldeinformationsverwaltung, Dienst `cockpit`), wenn ein brauchbares Backend
   da ist und `COCKPIT_KEYRING` nicht `0` ist. Die Backends `fail` und `null` zählen als „kein Tresor“.

Auf dem Server (vorbereitet, [[server]]) gibt es keinen Tresor: `COCKPIT_KEYRING=0`, jedes Geheimnis ist eine mit
`systemd-creds` verschlüsselte Datei auf dem LUKS-Volume, die systemd beim Start entschlüsselt und über
`COCKPIT_<NAME>_FILE` übergibt. Das ist eine Abweichung von Grundregel 4 und braucht die Freigabe F12.

Geheimnisse aus Umgebung oder Datei sind schreibgeschützt (`writable()` falsch); `put()` schreibt nur in den Tresor,
loggt nie den Wert und wirft nie. `describe()` und der Befehl `secrets` zeigen Name, Quelle und „gesetzt“, nie den Wert.

| Name | Variable | Eintrag im Tresor | Herkunft |
|---|---|---|---|
| `db_key` | `COCKPIT_DB_KEY` | `db_key-<data_id>` | von `init-data` erzeugt (32 Zufallsbytes), nie getippt |
| `bank_pin` | `COCKPIT_BANK_PIN` | `bank_pin-<Zugangsname>` | `bank-einrichten`, mindestens 5 Zeichen |
| `backup_passphrase` | `COCKPIT_BACKUP_PASSPHRASE` | `backup_passphrase` | `set-secret`, mindestens 16 |
| `webhook_secret` | `COCKPIT_WEBHOOK_SECRET` | `webhook_secret` | `set-secret`, mindestens 32 |
| `anthropic_api_key` | `COCKPIT_ANTHROPIC_API_KEY` | `anthropic_api_key` | `set-secret`, mindestens 20 |
| `imap_password` | `COCKPIT_IMAP_PASSWORD` | `imap_password` | `set-secret`, mindestens 6 |
| `fints_produkt_id` | `COCKPIT_FINTS_PRODUKT_ID` | `fints_produkt_id` | `set-secret`, mindestens 10 |

Nur `db_key` und `bank_pin` sind „gescoped“: ein zweiter Datenordner überschreibt nie den Schlüssel des ersten, und
jede Bankanmeldung hat ihre eigene PIN. Alle übrigen gelten für den ganzen Rechner. Die Mindestlängen stehen in
`cmd_set_secret()` bzw. `cmd_bank_einrichten()`; `set-secret` nimmt nur Namen aus `secretstore.TYPED` an und fragt
verdeckt zweimal (`getpass`). Die Login-Passphrase ist kein Tresor-Geheimnis, sondern ein Hash in `auth.json`.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

- Der Docstring von `paths.py` sagt „Real commands refuse a demo folder and vice versa“. Im Code ruft aber kein Befehl
  `paths.current()` mit `expect_kind` auf; die Prüfung existiert, wird nicht genutzt.
- Ist `COCKPIT_DB_KEY` (oder `COCKPIT_BANK_PIN`) gesetzt, gilt der Wert für jeden Datenordner bzw. jede
  Bankanmeldung; der Scope greift nur im Tresor.
- Die Befehlsliste im Docstring von `cli.py` nennt bei `set-secret` nur zwei Namen und fehlt bei `ki-freigabe`,
  `mail-*` und `bank-*`.

## Tests

- `tests/test_paths.py`: Repo-Sperre (auch nachträglich), nicht leerer Ordner, fehlende Variable, fehlende
  Markierung, Artprüfung von `layout_of()`, Inhalt der Markierung.
- `tests/test_secretstore.py`: Reihenfolge Umgebung → Datei → Tresor, fehlende Datei fällt nicht durch,
  schreibgeschützte Umgebungswerte, ohne Tresor wird nichts gespeichert, `describe()` ohne Werte, `selftest()` räumt
  auf.
- `tests/test_cli.py`: `init-data` mit Schlüssel im Tresor, ohne Tresor verweigert, im Repo verweigert; `secrets`
  ohne Werte.

## Verwandte Seiten

[[architektur]] · [[datenbank]] · [[backup-und-wiederherstellung]] · [[sicherheit-und-zugang]] · [[demo]]
