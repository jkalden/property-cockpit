---
title: Jahreserklärungen
type: funktion
status: entwurf
updated: 2026-12-02
code: [cockpit/erklaerungen.py, cockpit/web_erklaerungen.py, cockpit/config/erklaerungen.yaml, cockpit/ustva.py, cockpit/mailledger.py, cockpit/exportpaket.py, tests/test_erklaerungen.py, tests/test_jahr_person.py]
quellen: [notes/ustva-und-e-rechnung.md, https://www.gesetze-im-internet.de/estg/__11.html]
---

# Jahreserklärungen

## Zweck

Arbeitsblätter für die Jahreserklärungen, Zeile für Zeile mit den Buchungen dahinter, zum Abtippen in Mein ELSTER:
USt-Jahreserklärung (USt 2 A), Anlage V für eine Person, Anlage FE-V-Objekt für eine Gemeinschaft mit Verteilung auf
die Beteiligten. Das Cockpit bereitet vor, berät nicht und übermittelt nichts.

## Ablauf

1. `/erklaerungen?jahr=…` listet je Rechtsträger die Blätter des Jahres: USt-Jahreserklärung für jedes Steuerkonto mit
   Umsatzsteuer, je Objekt mit Buchungen im Jahr eine Anlage V (Person) oder FE-V-Objekt (GbR, Gemeinschaft). Für eine
   GmbH gibt es keine Blätter (Buchhaltungssoftware).
2. Das Blatt zeigt oben, was vor dem Bestätigen zu klären ist, darunter jede Zeile mit Zeilennummer, Kennzahl, Betrag
   und aufklappbaren Posten.
3. Was eine Wertung braucht, trägst du ein: unter `/erklaerungen/angaben` AfA (je Objekt), an das Finanzamt gezahlte
   und vom Finanzamt erstattete Umsatzsteuer; unter `/erklaerungen/kategorien` einmal je Beleg-Kategorie die
   Werbungskosten-Art. Bei Belegen der Zahltag (unter dem Beleg in den [buecher](buecher.md)).
4. „Arbeitsblatt bestätigen“ speichert die Zeilen mit Herleitung als Fassung; danach „als übermittelt markieren“ mit
   Datum. Ändern sich die Daten später, sagt das Blatt es.

## Regeln im Code

- **Zufluss und Abfluss** (§ 11 EStG): Mieten zählen im Jahr der Zahlung (von Hand gemeldete: im Mietmonat, das Blatt
  vermerkt es), Ausgaben im Jahr, in dem der Beleg bezahlt wurde. Ein Beleg ohne Zahltag ist ein offener Punkt und
  zählt nicht (`erklaerungen.jahreswerte`). Die Zehn-Tage-Regel für wiederkehrende Zahlungen (§ 11 Abs. 1 S. 2) wendet
  das Cockpit nicht selbst an.
- **Miete aufgeteilt** in Miete, Umlagen und Umsatzsteuer nach dem Verhältnis Nettomiete zu Nebenkosten in den
  Bedingungen des Mietmonats (`_nebenkosten_anteil`); Wohnung oder andere Räume nach der Art der Einheiten des
  Vertrags; gemischte oder unklare Art ist eine Frage.
- **Werbungskosten brutto**, die enthaltene Vorsteuer zusätzlich in ihrer Zeile: so fragt die Anlage V 2025 („darin
  enthaltene Vorsteuer“).
- **Keine Wertung durch den Code**: AfA, Werbungskosten-Art einer Kategorie und die Umsatzsteuer-Zahlungen an und vom
  Finanzamt sind deine Angaben mit Begründung (`steuer_angabe`, `kategorie_zeile`); die zuletzt eingetragene gilt.
  Hat ein Rechtsträger mehrere Objekte, wird die Umsatzsteuer-Zahlung nicht verteilt, sondern gefragt.
- **Verteilung** (`verteilung`, `verteilen`): nur nach Beteiligungen, die das ganze Jahr galten und 100 % ergeben;
  ein Wechsel im Jahr oder eine unklare Quote ist eine Frage, keine zeitanteilige Schätzung. Cent-Reste an den
  größten Anteil.
- **USt-Jahreserklärung** (`ust_jahr`): dieselben Posten wie die [ustva](ustva.md) über zwölf Monate (Soll- oder
  Ist-Versteuerung des Steuerkontos); Vorauszahlungssoll = Summe der als übermittelt markierten Voranmeldungen
  (Kz 83) zuzüglich Sondervorauszahlung (Kz 39); fehlt eine, ist das ein offener Punkt.
- **Kein Katalog, kein Blatt**: Zeilen stehen mit Quelle in `config/erklaerungen.yaml`; Zeilen ohne belegte Nummer
  stehen dort mit `null` und erscheinen als „nicht belegt“. Gerundet wird nicht, weil für diese Vordrucke keine
  Rundungsregel gelesen wurde.

**Einkünfte einer Person** (`person_uebersicht`, `/erklaerungen/person/<rt>/<jahr>`): eigene Anlagen V je Objekt,
Anteile an vermietenden Gemeinschaften nur aus deren BESTÄTIGTEN FE-V-Objekt-Blättern (sonst „fehlt“ und ein offener
Punkt), Handel aus mail-to-ledger. Mittelbare Beteiligungen über eine GmbH sind keine Einkünfte der Person und
fehlen bewusst.

**mail-to-ledger** (`cockpit/mailledger.py`): Eingelesen wird nur die Jahres-CSV, die du dort herunterlädst; die
Datenbank von mail-to-ledger fasst das Cockpit nicht an. Die Kopfzeile muss genau der Spaltenliste aus
`mail_to_ledger/books/export.py` entsprechen (gelesen am 02.12.2026), Varianten Standard und Excel-DE. Eine Zeile ohne
EUR-Betrag, mit Datum außerhalb des Jahres oder unbekannter Richtung weist die ganze Datei ab. Ein neuer Import
ersetzt den alten (bleibt markiert stehen). Die Einkunftsart ist deine Angabe mit Begründung
(`einkunftsart_handel`); mail-to-ledger und Cockpit werten nicht.

**Exportpaket** (`cockpit/exportpaket.py`, Knopf „Exportpaket (ZIP)“, nur per POST): je Rechtsträger und Jahr eine
ZIP-Datei zum Herunterladen mit `LIESMICH.txt`, `buchungen.csv` (Semikolon, Dezimalkomma, Formel-Schutz für Text),
`angaben.csv`, `arbeitsblaetter.json`, `ustva.json`, `mail-to-ledger.csv` und den Belegdateien. Es werden nur Dateien
innerhalb des Datenordners gelesen; andere Pfade werden übersprungen und in `LIESMICH.txt` genannt. Die ZIP-Datei ist
nicht verschlüsselt, das steht in `LIESMICH.txt`. Jeder Export steht im Protokoll. Versendet wird nichts.

## Daten

`steuer_angabe`, `kategorie_zeile`, `arbeitsblatt` (Migration 11); `beleg.bezahlt_am`, `beleg.bezahlt_umsatz_id`,
`buchung.rechnungsdatum` (Migration 10); `ml_import`, `ml_zeile` (Migration 12). Siehe [datenbank](../system/datenbank.md).

## Grenzen und offene Punkte

- Kataloge: USt 2 A 2025 und 2026, Anlage V 2025, FE-V-Objekt 2025 ohne Kennzahlen (nicht gefunden); zwei
  FE-V-Zeilen (Umsatzsteuer an und vom Finanzamt) ohne belegte Nummer. Formulare 2026 für Anlage V und Feststellung
  noch nicht gefunden.
- Nicht gebaut: Anlage FB und ESt 1 B als Blatt (nur die Verteilung), Erhaltungsaufwand verteilt auf mehrere Jahre,
  AfA bewegliche Wirtschaftsgüter, § 15a, Zeilen der Einkommensteuer-Anlagen für Anteile und Handel (nicht
  recherchiert; die Übersicht zeigt Beträge ohne Zeilennummer), DATEV-Import für die GmbH (Formatbeschreibung nicht
  gelesen), Rückrechnung eines abgegebenen Jahres (Prüfschritt, braucht echte Daten). Siehe [backlog](../../backlog.md).

## Tests

`tests/test_jahr_person.py`: beide Exportvarianten von mail-to-ledger, falsche Kopfzeile, Zeile außerhalb des Jahres,
fehlender Betrag, Ersetzen eines Imports, Anteile nur aus bestätigten Feststellungen, Einkunftsart als Angabe,
Exportpaket (Inhalt, Formel-Schutz, keine Datei von außerhalb des Datenordners), Seiten.


`tests/test_erklaerungen.py`: Aufteilung der Miete, Zahltag und Kategorie bei Ausgaben, Angaben, Verteilung nur bei
ganzjähriger Beteiligung, FE-V-Objekt mit Verteilung, Bestätigen und Übermittelt, Anlage V mit Kennzahlen, kein Blatt
ohne Katalog, USt-Jahreserklärung gegen übermittelte Voranmeldungen, Seiten.

## Verwandte Seiten

[buecher](buecher.md) · [ustva](ustva.md) · [stammdaten](stammdaten.md) · [externe-quellen](../referenz/externe-quellen.md) · [grundregeln](../referenz/grundregeln.md)
