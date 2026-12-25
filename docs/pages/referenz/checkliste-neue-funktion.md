---
title: Checkliste für eine neue Funktion
type: referenz
status: entwurf
updated: 2026-12-25
code: [cockpit/db.py, cockpit/audit.py, cockpit/samples/__init__.py, cockpit/samples/familie.yaml, cockpit/static/app.css, cockpit/web.py, tests/conftest.py, tests/test_guards.py, tests/test_bank.py]
quellen: [docs/CLAUDE.md]
---

# Checkliste für eine neue Funktion

Abgeleitet daraus, wie die Meilensteine M0 bis M9 gebaut sind. Was davon ein Test erzwingt und was nur Gewohnheit
ist, steht jeweils dabei.

## Daten

- [ ] **Migration anhängen**, nie eine alte ändern. `db.MIGRATIONS` ist eine Liste; `migrate` führt nur Einträge ab
  `PRAGMA user_version` aus, eine geänderte alte Migration erreicht bestehende Datenbanken also nie. Jede Migration
  beginnt mit einem Kommentar, der Nummer, Meilenstein und Absicht nennt ([datenbank](../system/datenbank.md)). *Kein Test prüft, dass alte Einträge unverändert
  bleiben.*
- [ ] **Geld in ganzen Cent, Zeiten als UTC-ISO-Text**, Geschäftsdaten als Kalendertag (Docstring `db.py`).
- [ ] **„unklar“ statt raten**: Auswahlfelder mit `CHECK (… 'unklar')`, leere Felder bedeuten unklar; was offen ist,
  wird ein `Hinweis` für die Prüfliste ([grundregeln](grundregeln.md), Regel 1).
- [ ] **Nicht überschreiben, nicht löschen**: archivieren, mit Gültigkeit fortschreiben oder stornieren und ersetzen
  (Beispiele: `einheit_ust`, `vertragsbedingung`, `buchung`).

## Nachvollziehbarkeit

- [ ] **Protokolleintrag** mit `audit.log` für jede Entscheidung des Eigentümers und jeden Lauf, im selben
  `DB.tx` wie die Änderung. Einträge halten Ids, Anzahlen, Daten und Beträge, nie Dokumenttext und nie ein Geheimnis
  (Docstring `audit.py`). Das Protokoll ist per Trigger nur anhängend (`test_db.py`).
- [ ] **Herkunft mitschreiben**: Zitat, Seite und Hash (lease-desk), Quelle der Regel (`fristen.yaml`,
  `ustva.yaml`), Herleitung je Zahl (`steuerwert`).

## Externe Bibliotheken und Dienste

- [ ] **Eine Datei je Bibliothek** hinter einer Tür: `anthropic` nur in `ki.py` und `ki_frage.py`, `imaplib` nur in `mail.py`, `fints`
  nur in `bank_fints.py`, `keyring` nur in `secretstore.py`, `sqlcipher` nur in `db.py`. Neue Bibliothek: Eintrag in
  `test_no_module_that_could_send_or_start_a_process` bzw. eigener Wächter in `tests/test_guards.py`.
  *pypdf und Pillow sind bisher nicht auf eine Datei beschränkt.*
- [ ] **Test gegen die installierte Bibliothek**, wenn Namen oder Felder von ihr abhängen (Vorbild
  `test_bank.py::test_the_library_has_the_names_the_adapter_uses` mit `pytest.importorskip`).
- [ ] **Aktuelle Doku lesen und mit Datum vermerken** (Docstring, YAML oder `notes/`), dann in [externe-quellen](externe-quellen.md)
  eintragen ([grundregeln](grundregeln.md), Regel 9).
- [ ] **Geheimnisse** nur über `secretstore` (Eintrag in `ENV`, bei getippten in `TYPED`, Mindestlänge in
  `cli.cmd_set_secret`).

## Beispieldaten und Tests

- [ ] **Demo-Daten aus der erfundenen Familie** (`cockpit/samples/familie.yaml`, Postleitzahlen mit 00, Adressen auf
  `.example`); Ergänzungen als eigenes Modul unter `cockpit/samples/` wie `postfach_demo.py`. Ein Demo-Ordner öffnet
  nie eine Netzverbindung. `test_samples.py` und `test_guards.py` prüfen Erfundenheit, Mail-Adressen, IBANs und
  Steuernummern.
- [ ] **Tests offline**: `conftest.py` sperrt das Netz, ersetzt den Keyring und leert `COCKPIT_*`. Externe Dienste
  werden durch Stellvertreter ersetzt (`Skript`, `FakeIMAP`, Aufnahme/Wiedergabe in [goldset-und-messung](../funktionen/goldset-und-messung.md)).
- [ ] **Fallen testen**: für jede Regel „nie raten“ ein Test mit dem verlockenden falschen Wert.

## Web-Seiten

- [ ] **Nach POST umleiten** (303), bei Eingabefehlern dieselbe Seite mit 422 und Feldfehlern. So wiederholt ein
  Neuladen nichts (Entscheidung zu M4 laut `log.md`).
- [ ] **Kein JavaScript, kein Inline-Script**: CSP `script-src 'self'`; `test_app.py::test_security_headers` prüft,
  dass kein `<script` in der Seite steht. Formulare brauchen kein Token, das `Origin` prüft die App.
- [ ] **Login gilt automatisch** für neue Routen (Middleware in `app.py`); einen Test „Seite braucht Anmeldung“
  dazuschreiben.
- [ ] **Breite Tabellen als Karten**: `<table class="cards">` und `data-label` an jeder Zelle; unter 560 px stellt
  `app.css` sie als Karten dar ([sicherheit-und-zugang](../system/sicherheit-und-zugang.md) für den Handy-Zugang).
- [ ] **Hinweise** auf der Prüfliste (`web._eingang_hinweise` bzw. eine eigene `hinweise(con)`), wenn der Eigentümer
  etwas tun muss. *Die Startseite zählt nur einen Teil der Hinweise mit (Stammdaten, Fristen, Verträge); Eingang,
  Bücher und UStVA fehlen dort.*

## Doku

- [ ] Funktionsseite unter `docs/pages/funktionen/` nach dem Schema in `docs/CLAUDE.md`, betroffene Seiten
  nachziehen, `updated` setzen.
- [ ] `docs/index.md` ergänzen, Eintrag in `docs/log.md` anhängen, Offenes in `docs/backlog.md`.

## Verwandte Seiten

[grundregeln](grundregeln.md) · [externe-quellen](externe-quellen.md) · [befehle](befehle.md) · [tests-und-ci](../system/tests-und-ci.md) · [datenbank](../system/datenbank.md)
