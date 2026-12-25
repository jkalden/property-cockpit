---
title: Datenbank
type: system
status: stabil
updated: 2026-12-03
code: [cockpit/db.py, cockpit/audit.py, cockpit/secretstore.py, tests/test_db.py]
quellen: []
---

# Datenbank

## Zweck

Eine SQLite-Datei `cockpit.db` im Datenordner hält alles außer den Dokumentdateien. Echte Daten sind mit SQLCipher
verschlüsselt, das Schema wächst über nummerierte Migrationen, und das Protokoll lässt sich nur ergänzen.

## Öffnen und Schlüssel

- **Echte Daten**: `key_for(lay)` holt den Schlüssel aus dem Tresor (`db_key-<data_id>`,
  [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md)); fehlt er, `DatabaseError` mit dem Namen des Tresoreintrags. Der Schlüssel sind
  32 Zufallsbytes als 64 Hex-Zeichen (`new_key()`), erzeugt von `init-data`, nie getippt.
- `connect()` prüft das Format (`^[0-9a-f]{64}$`) und setzt ihn als Rohschlüssel `PRAGMA key = "x'…'"` über das Paket
  `sqlcipher3`. Fehlt das Paket, `DatabaseError` („real data needs an encrypted database“). Ein falscher Schlüssel
  fällt beim ersten Lesen auf (`DatabaseError`).
- **Demo**: `key_for()` liefert `None`, die Datei ist einfaches SQLite (Modul `sqlite3`).
- Jede Verbindung: Autocommit (`isolation_level = None`), `Row`-Fabrik, `PRAGMA foreign_keys=ON`, WAL-Modus (außer
  `readonly=True`, das mit `mode=ro` öffnet), Timeout 30 s. `is_encrypted()` erkennt Verschlüsselung daran, dass die
  Datei nicht mit dem SQLite-Kopf beginnt.
- `session(lay)` öffnet eine Verbindung je Aufruf und schließt sie danach.
- Geldbeträge sind ganze Cent, Zeitpunkte UTC-ISO-Text, Geschäftsdaten Kalenderdaten.

## Migrationen

`migrate()` liest `PRAGMA user_version` und spielt jede fehlende Migration in einer eigenen `BEGIN IMMEDIATE`-
Transaktion ein, setzt danach `user_version` und committet; ein Fehler rollt die Migration zurück. `_statements()`
trennt die Anweisungen und hält Trigger-Körper zusammen. Aufgerufen von `create()` (neuer Ordner) und beim Start von
`create_app()`.

| Nr. | fügt hinzu |
|---|---|
| 1 | Rahmen: `settings`, `sessions`, `login_attempts`, `protokoll` mit zwei Triggern gegen UPDATE und DELETE |
| 2 | Stammdaten: `rechtstraeger`, `objekt`, `einheit`, `beteiligung`, `einheit_ust`, `steuerkonto`, `partei`, `konto`, `vorgang`, `pruefpunkt` |
| 3 | Verträge: `vertrag`, `vertrag_einheit`, `vertragsbedingung` (gültig ab, Storno), `vertrag_beleg` (Zitat, Seite, SHA-256 aus lease-desk) |
| 4 | Fristen und Abläufe: `steuerkonto.land`, `frist_status`, `aufgabe`, `termin`, `job_lauf`, `hook_seen` |
| 5 | Mietkontrolle: `vertrag.konto_id`, `csv_profil`, `umsatz_import`, `umsatz`, `zuordnung`, `soll_bestaetigung` |
| 6 | Eingang: `dokument`, `eingang` (Karten), `beleg`, `ki_lauf`, `ki_cache`; `dokument_id` an `aufgabe` und `termin` |
| 7 | Mail: `mail`, `mail_absender`, `mail_sync`; `dokument.quelle`, `dokument.mail_id`, `eingang.entwurf` |
| 8 | Bank: `bank_zugang` (Zustand einer Anmeldung, nie PIN oder TAN), `bank_abruf` |
| 9 | Bücher und UStVA: `steuerkonto.versteuerung`, `buchung` (eindeutig je aktivem `schluessel`), `vorsteuer_anteil`, `steuerfall`, `steuerwert` |
| 10 | Zahltag der Belege: `beleg.bezahlt_am`, `beleg.bezahlt_umsatz_id`, `buchung.rechnungsdatum` |
| 11 | Jahreserklärungen: `steuer_angabe`, `kategorie_zeile`, `arbeitsblatt` ([jahreserklaerungen](../funktionen/jahreserklaerungen.md)) |
| 12 | Jahres-CSV aus mail-to-ledger: `ml_import`, `ml_zeile` |
| 13 | Objektwerte: `wertansatz` (Stichtag, Wert, Methode, Quelle, Storno), `massnahme`, `beleg.massnahme_id` ([ueberblick-und-frage](../funktionen/ueberblick-und-frage.md)) |
| 14 | Marktdaten: `marktpunkt` (eindeutig je aktivem Quelle, Reihe, Stichtag, Objekt; Storno), `markt_abruf` ([markt](../funktionen/markt.md)) |

## Transaktionen

`tx(con)` öffnet `BEGIN IMMEDIATE` unter `WRITE_LOCK` und committet am Ende, bei jeder Ausnahme `ROLLBACK`. Ist die
Verbindung schon in einer Transaktion, tritt ein verschachteltes `tx()` ihr bei: alles wird gemeinsam übernommen oder
verworfen. `WRITE_LOCK` ist ein prozessweites `threading.RLock`; es verhindert, dass zwei Schreiber im selben Prozess
erst am Busy-Timeout von SQLite warten. Leser laufen dank WAL daneben. Zwischen Prozessen (CLI neben laufendem
Server) bleibt nur der Timeout von 30 s.

## Protokoll (`audit.py`)

- Tabelle `protokoll`: `at`, `actor`, `action`, `tbl`, `row_id`, `before_json`, `after_json`, `note`.
- Die Trigger `protokoll_no_update` und `protokoll_no_delete` brechen jedes UPDATE und DELETE ab, egal von wem.
- `audit.log()` schreibt in der laufenden Transaktion des Aufrufers, sonst in einer eigenen. Akteure sind `owner`
  (`audit.OWNER`) und `system` (`audit.SYSTEM`, Vorgabe). Abläufe von n8n laufen als `system`, per Knopf als `owner`.
- Einträge enthalten laut Modul Kennungen, Zahlen, Daten und Beträge, nie Dokumenttext und nie ein Geheimnis.
  `recent()` und `last()` lesen für die Betrieb-Seite.

## Grundsatz: nichts löschen, nur umkehren mit Grund

Fachliche Zeilen werden nicht gelöscht: Stammdaten bekommen `archiviert_am`; Vertragsbedingungen, Zuordnungen,
Belege, Buchungen, Wertansätze und Marktpunkte bekommen `storniert_am` und `storno_grund` (Buchungen zusätzlich `ersetzt_durch`); zeitabhängige
Werte enden mit `gueltig_bis` und `ersetzt_durch`. Echte `DELETE` gibt es im Code nur für Hilfs- und
Zuordnungszeilen: `sessions` (Logout), `hook_seen` (älter als ein Tag), `settings.ki_freigabe` (Entzug),
`mail` mit Status `unbekannt` bei „ignorieren“, `soll_bestaetigung` (beim Neusetzen) und `vertrag_einheit` (beim
Ändern der Einheiten). Jede der fachlichen Löschungen schreibt einen Protokolleintrag (bei `vertrag_einheit` mit
vorher/nachher). Einstellungen in `settings` werden überschrieben. Maßnahmen (`massnahme`) und die Zuordnung eines
Belegs zu einer Maßnahme werden geändert, jeweils mit vorher/nachher im Protokoll.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`. Es gibt keine Rückwärts-Migration; `create()` verweigert eine schon
vorhandene Datei.

## Tests

`tests/test_db.py`: echte Datenbank verschlüsselt, falscher Schlüssel abgewiesen, einfaches SQLite kann sie nicht
lesen, fehlender Schlüssel gibt klare Meldung, Schlüsselformat, Demo unverschlüsselt, Schlüssel je Datenordner,
Protokoll nur anhängbar, Migrationen wiederholbar.

## Verwandte Seiten

[architektur](architektur.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [backup-und-wiederherstellung](backup-und-wiederherstellung.md) · [stammdaten](../funktionen/stammdaten.md)
