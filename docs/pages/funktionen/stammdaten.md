---
title: Stammdaten
type: funktion
status: entwurf
updated: 2026-12-02
code: [cockpit/stammdaten.py, cockpit/web.py, cockpit/db.py, cockpit/cli.py, tests/test_stammdaten.py, tests/test_web_stammdaten.py]
quellen: []
---

# Stammdaten

## Zweck

Die Stammdaten halten fest, wem was gehört und wer mit wem zu tun hat: Rechtsträger, Beteiligungen, Objekte,
Einheiten, Steuerkonten, Parteien, Konten, Vorgänge und offene Fragen (Prüfpunkte). Alle anderen Funktionen bauen
darauf auf. Grundsatz: Was nicht bekannt ist, bleibt leer und heißt „unklar“; nichts wird geraten, nichts gelöscht.

## Ablauf

- `/stammdaten` zeigt je Bereich (Rechtsträger, Objekte, Einheiten, Steuerkonten, Konten, Parteien, Vorgänge) eine
  Liste ohne archivierte Zeilen. IBANs erscheinen gekürzt (`stammdaten.short_iban()`).
- `/neu/<art>` legt an, `/e/<art>/<id>` zeigt und ändert. Nach jedem erfolgreichen POST folgt ein Redirect (303),
  ein Neuladen schickt also nichts doppelt. Fehlerhafte Eingaben kommen mit 422 und Feldmeldung zurück.
- Auf der Seite eines Rechtsträgers stehen seine Gesellschafter, seine eigenen Beteiligungen, Steuerkonten und Konten;
  auf der Seite eines Objekts die Eigentümer und die Einheiten mit der heute geltenden USt-Option.
- Beteiligungen: `/neu/beteiligung` (Halter, Ziel, Quote, gültig ab, Quelle, Status), danach auf `/e/beteiligung/<id>`
  „ab Datum ändern“, „beenden“ oder Status/Quelle korrigieren.
- USt-Option einer Einheit: Formular auf `/e/einheit/<id>` mit Option, „ab“ und Quelle; die Seite zeigt die Historie.
- `/anteile?stichtag=…` rechnet für jedes Objekt die Endhalter mit Prozent und Weg aus. Beispiel der erfundenen Familie
  am 2026-12-01: Objekt HK gehört der GBR-HK; KH hält 85 % (50 % direkt plus 50 % × 70 % über die NUF), OH 15 %,
  angezeigt als Weg „GBR-HK → NUF → KH“.
- `/pruefliste` zeigt oben die automatischen Hinweise aller Module, darunter die offenen Prüfpunkte (z. B. D1, D2 der
  Beispielfamilie) mit Antwortfeld; beantwortete stehen unten und lassen sich wieder öffnen.
- „Archivieren“ blendet eine Zeile aus Listen und Auswahlfeldern aus.

## Regeln im Code

- **Leer heißt unklar.** `stammdaten.clean()` speichert leere Felder als NULL. Pflichtauswahlfelder ohne Eingabe
  bekommen `unklar` (`SINGLE_STATUS_DEFAULTS`), Vorgänge und Aufgaben `offen`. Jede Hauptzeile trägt `status`
  `bestaetigt` oder `unklar`; neue Zeilen starten mit `unklar`, wenn nichts gewählt ist.
- **Prüfung der Eingaben** in `clean()`: Auswahlwerte nur aus der Liste, Verweise müssen existieren, Flächen als
  deutsche oder englische Zahl (`parse_decimal()`), nicht negativ; Datum ISO oder `TT.MM.JJJJ` (`parse_date()`).
  Kürzel sind eindeutig ohne Rücksicht auf Groß-/Kleinschreibung (`COLLATE NOCASE`), Fehler „schon vergeben“.
- **Beschreibende Felder** werden an Ort und Stelle geändert (`stammdaten.update()`); das Protokoll hält vorher und
  nachher fest, nur geänderte Felder, IBANs gekürzt (`_public()`).
- **Beteiligungen mit Gültigkeit** (`add_beteiligung()`, `change_beteiligung()`, `end_beteiligung()`):
  - Ziel ist entweder ein Rechtsträger (`rt:<id>`) oder ein Objekt (`obj:<id>`), nie beides (auch per CHECK in der DB).
  - Quote leer = unklar, sonst größer 0 und höchstens 100, gespeichert ohne Nullen am Ende („12,50“ → `12.5`).
  - Eine Änderung überschreibt nie: die alte Zeile endet am Vortag des neuen Beginns, bekommt `ersetzt_durch`, eine
    neue Zeile beginnt. Der neue Beginn muss nach dem alten liegen; eine beendete oder ersetzte Zeile ist gesperrt.
  - Nur Status und Quelle dürfen nachträglich korrigiert werden (`set_beteiligung_status()`), Quote und Daten nicht.
  - Kein Rechtsträger an sich selbst; keine Ringbeteiligung (`_creates_cycle()`). Direkt und zusätzlich über eine
    Gesellschaft zu halten ist kein Ring.
- **USt-Option je Einheit** (`set_ust()`): Werte `ja`, `nein`, `unklar`. Der erste Eintrag darf ohne Datum sein;
  jede weitere Änderung braucht ein „ab“ nach dem bisherigen Beginn, die alte Zeile endet am Vortag.
  `ust_am()` liefert die an einem Tag geltende Option, ohne Eintrag `unklar`.
- **Anteile werden gerechnet, nie gespeichert** (`anteile()`): von jedem Objekt aus über die am Stichtag gültigen
  Beteiligungen bis zu Personen oder zu Gesellschaften ohne erfasste Gesellschafter („Gesellschafter nicht
  erfasst“). Eine unklare Quote auf dem Weg macht den Anteil unklar („Quote unklar“). Mehrere Wege zum selben Halter
  werden addiert. Archivierte Rechtsträger zählen nicht. Taucht ein Rechtsträger auf seinem eigenen Weg wieder auf,
  wird er dort als Endhalter gezählt statt weiter verfolgt (Schutz gegen Ringe in Altdaten).
- **Hinweise für die Prüfliste** (`stammdaten.hinweise()`): GmbH/GbR/Gemeinschaft ohne Gesellschafter; Quoten mit
  Unklaren oder mit Summe ungleich 100 %; Nicht-Person ohne Steuerkonto; Objekt ohne Eigentümer oder ohne Einheit;
  Einheit mit unklarer USt-Option; Steuerkonto ohne Steuernummer; unbestätigte Rechtsträger und Objekte (als „info“).
  Die Prüfliste (`/pruefliste` in `web.py`) mischt dazu die Hinweise aus Fristen, Eingang, Mail, Bank, Büchern, UStVA,
  Mieten und Verträgen.
- **Prüfpunkte**: `answer()` speichert Antwort und Datum (`erledigt_am`), `reopen()` leert nur das Datum; die Antwort
  bleibt stehen. Echte Prüfpunkte kommen per `cockpit pruefpunkte-import DATEI` aus einer privaten YAML-Datei; liegt
  sie in einem Git-Repo, bricht der Befehl ab, vorhandene Kürzel werden übersprungen (`cmd_pruefpunkte_import()` in
  `cockpit/cli.py`).
- **Nie gelöscht**: `archive()` setzt `archiviert_am`. Jede Schreibaktion schreibt einen Eintrag ins Protokoll
  (`anlegen`, `aendern`, `aendern_ab`, `beenden`, `ust_option`, `archivieren`, `beantworten`, `wieder_oeffnen`).
- Alle Seiten sind reines HTML ohne JavaScript; ohne Anmeldung leitet GET auf den Login um, POST bekommt 401.

## Daten

Tabellen aus Migration 2 in `cockpit/db.py`: `rechtstraeger`, `objekt`, `einheit`, `beteiligung` (`quote` als Text,
`gueltig_von`, `gueltig_bis`, `quelle`, `ersetzt_durch`), `einheit_ust` (`option`, `gueltig_von`, `gueltig_bis`,
`ersetzt_durch`), `steuerkonto` (später ergänzt um `land` und `versteuerung`), `partei`, `konto`, `vorgang`,
`pruefpunkt` (`antwort`, `erledigt_am`). Über dieselben generischen Formulare laufen auch `aufgabe` und `termin`
(siehe [fristen-und-kalender](fristen-und-kalender.md)). Jede Änderung zusätzlich in `protokoll`.

## Grenzen und offene Punkte

Siehe [backlog](../../backlog.md).

- Wiederherstellen archivierter Zeilen ist nicht gebaut; es gibt keine Route dafür.
- Archivieren prüft keine Abhängigkeiten: offene Beteiligungen, Verträge oder Konten eines archivierten
  Rechtsträgers bleiben unverändert bestehen.
- Die Ringprüfung `_creates_cycle()` schaut auf alle Zeilen ohne `gueltig_bis`, unabhängig vom Datum, während
  `anteile()` und `hinweise()` nach Stichtag rechnen.
- `hinweise()` summiert Quoten auch von archivierten Haltern, `anteile()` lässt sie weg; die beiden können also
  voneinander abweichen.
- Eine leere Antwort auf einen Prüfpunkt wird stillschweigend verworfen (Redirect ohne Fehlermeldung).

## Tests

- `tests/test_stammdaten.py`: Zahl- und Datumsformate, Pflichtfelder, eindeutige Kürzel, Verweise, Protokoll mit
  vorher/nachher, Archivieren statt Löschen, gekürzte IBAN im Protokoll, Beteiligungen (Vortag-Regel, späteres
  Datum, Quotengrenzen, unklare Quote, Selbst- und Ringbeteiligung, Beenden), Anteile der Beispielfamilie und nach
  Stichtag, USt-Historie, Hinweise, Demo-Lader nur für Demo-Daten.
- `tests/test_web_stammdaten.py`: alle Seiten ohne `<script>`, Anteilsseite, Anlegen/Ändern/Archivieren per Formular,
  422 bei Fehlern, Beteiligung mit künftigem Beginn, USt-Formular, Prüfpunkt beantworten und wieder öffnen, 404,
  Anmeldepflicht, `pruefpunkte-import` mit Git-Sperre.

## Verwandte Seiten

[vertraege-und-lease-desk](vertraege-und-lease-desk.md) · [mietkontrolle](mietkontrolle.md) · [fristen-und-kalender](fristen-und-kalender.md) · [csv-import](csv-import.md) · [bank-fints](bank-fints.md)
