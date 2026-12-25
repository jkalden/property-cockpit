---
title: UStVA-Vorbereitung
type: funktion
status: zu-pruefen
updated: 2026-12-25
code: [cockpit/ustva.py, cockpit/config/ustva.yaml, cockpit/web_buecher.py, cockpit/templates/ustva.html, cockpit/templates/ustva_entwurf.html, cockpit/templates/ustva_blatt.html, tests/test_buecher.py]
quellen: ["BMF-Schreiben vom 29.12.2025, Vordruckmuster USt 1 A 2026 (laut ustva.yaml gelesen am 02.12.2026)"]
---

# UStVA-Vorbereitung

## Zweck

Das Cockpit bereitet die Umsatzsteuer-Voranmeldung je Steuerkonto und Zeitraum vor und rechnet jede Zahl
nachvollziehbar aus den [buecher](buecher.md)n und Verträgen. Der Eigentümer bestätigt, tippt die Zahlen in Mein ELSTER
und markiert die Anmeldung als übermittelt. Das Cockpit sendet nichts und berät
nicht.

## Ablauf

1. `/ustva`: je Steuerkonto mit monatlicher oder vierteljährlicher Anmeldung die letzten sechs Zeiträume mit Stand
   (Entwurf, bestätigt, übermittelt, berichtigt).
2. `/ustva/{steuerkonto}/{JJJJ-MM|JJJJ-Qn}`: der Entwurf. Oben „Vor dem Bestätigen zu klären“ mit Links; je Kennzahl
   Wert, Erläuterung und die Posten, aus denen sie besteht.
3. Im letzten Zeitraum des Jahres mit Dauerfristverlängerung: Sondervorauszahlung laut Festsetzung eintragen.
4. „Entwurf bestätigen“ (nur ohne offene Punkte), dann „Blatt zum Abtippen“, nach der Übermittlung „Als übermittelt
   markieren“ mit Datum.
5. Ändern sich die Daten nach dem Bestätigen, sagt die Seite es; eine neue Bestätigung wird nach „übermittelt“ zur
   berichtigten Anmeldung.

## Regeln im Code

**Katalog je Jahr** (`config/ustva.yaml`, `katalog`): je Jahr des Zeitraums eine Quelle, Rundungsregeln und die
Felder. Für 2026: Kz 81 (19 %), 86 (7 %), 48 (steuerfrei, u. a. Grundstücksvermietung), 66 (Vorsteuer), 39
(Sondervorauszahlung), 83 (Ergebnis). Ein Jahr ohne Katalog bekommt keinen Entwurf („kein Kennzahlen-Katalog mit
Quelle“); einen Katalog für 2027 gibt es nicht.

**Soll oder Ist** (`steuerkonto.versteuerung`)
- `soll`: Umsätze aus der Miete, die jeder laufende Vertrag des Rechtsträgers für die Monate des Zeitraums schuldet,
  bezahlt oder nicht (`_einnahmen_soll`); ist das Soll eines Monats unklar, ist das ein offener Punkt.
- `ist`: Mietbuchungen, deren Datum (bei Ja/Nein-Antworten der Mietmonat, mit Hinweis) im Zeitraum liegt; Buchungen
  mit unklarer USt sind offene Punkte.
- `unklar`: kein Entwurf.

**Vorsteuer**: Buchungen aus Belegen mit Rechnungsdatum im Zeitraum, mit ihrem abziehbaren Betrag. Ein Beleg mit
offener Vorsteuer-Frage ist ein offener Punkt.

**Rechnen** (`_rechnen`)
- Bemessungsgrundlage: Summe der Nettobeträge mit dem Steuerschlüssel des Feldes, Regel `euro_abrunden`: Cent
  abgeschnitten (laut Kommentar in der YAML die Lesart von „in vollen Euro (ohne Centbeträge)“).
- Steuer zu Kz 81/86: Satz auf die gerundete Bemessungsgrundlage, kaufmännisch auf Cent; die Erläuterung zeigt
  daneben die Summe der Steuer aus den Buchungen.
- Vorsteuer: Summe auf den Cent (`steuer: cent`).
- Sondervorauszahlung (Kz 39): nur im Dezember bzw. Q4, nur bei Dauerfristverlängerung `ja`, nur der Betrag, den der
  Eigentümer eingibt; das Cockpit rechnet ihn nicht. Fehlt er, ist das ein offener Punkt; ist die
  Dauerfristverlängerung `unklar`, ebenfalls.
- Ergebnis (Kz 83): Umsatzsteuer − Vorsteuer − Sondervorauszahlung.
- Felder ohne Posten bleiben leer („keine Umsätze“) und erscheinen nicht auf dem Blatt.

**Bestätigen, Stand festhalten, Änderung erkennen** (`bestaetigen`)
- Nur ein fertiger Entwurf. Er wird als `steuerfall` mit Fassung, Katalogquelle und Hash gespeichert; je Kennzahl ein
  `steuerwert` mit Herleitung (Liste der Posten) und Erläuterung.
- Gleiche Zahlen ein zweites Mal: abgelehnt („schon bestätigt“).
- Der Hash umfasst Kennzahl, Wert und die Posten; weicht der Live-Entwurf ab, zeigt die Seite „Die Daten haben sich
  geändert“.
- Eine neue Bestätigung ersetzt eine nur bestätigte Fassung (`ersetzt`). Nach `uebermittelt` wird sie Fassung + 1 mit
  `berichtigt = 1`; das Blatt zeigt dann Kz 10 = 1.

**Übermittelt** (`als_uebermittelt`): nur der Eigentümer, nur für eine bestätigte Fassung, Datum nicht in der
Zukunft. Bestätigte, nicht übermittelte Fassungen stehen auf der Prüfliste.

**Blatt** (`/ustva/…/blatt`): Steuerkonto, Steuernummer aus den [stammdaten](stammdaten.md), Fassung, Kennzahlen mit Wert und
Erläuterung, Vermerk „Vorbereitet vom Cockpit, keine Steuerberatung“.

**Kein XML-Export**: nicht gebaut. Grund laut `log.md`: Die Formatbeschreibung liegt nur im ELSTER-Entwicklerbereich.

## Daten

`steuerfall` (Steuerkonto, `ustva`, Zeitraum, Fassung, Status `bestaetigt|uebermittelt|ersetzt`, `berichtigt`,
Katalog, `werte_hash`, Daten), `steuerwert`, `settings` (`svz:<steuerkonto>:<jahr>`). Protokoll:
`ustva_bestaetigt`, `ustva_uebermittelt`, `sondervorauszahlung`.

## Grenzen und offene Punkte

- Die Kennzahlen, Texte und die Rundungs-Lesart des Katalogs sind aus `ustva.yaml` übernommen, nicht gegen den
  Vordruck geprüft.
- Kz 86 bleibt immer leer: Mieten erzeugen nur 19 % oder steuerfrei.
- Bei `ist` gilt für Ja/Nein-Antworten der Mietmonat statt des unbekannten Zahltags; die Seite weist darauf hin.
- Andere Felder des Vordrucks (§ 13b, § 15a, § 17, innergemeinschaftlich) füllt das Cockpit nicht (Kommentar in der
  YAML).
- Kein Katalog für 2027, also ab Januar 2027 kein Entwurf, bis ein Katalog mit Quelle eingetragen ist.

Siehe [backlog.md](../../backlog.md).

## Tests

`tests/test_buecher.py` (eine eigene `test_ustva.py` gibt es nicht): Entwurf nach Ist mit Herleitung und Rundung,
Soll zählt unbezahlte Miete, unklare Basis blockiert, kein Katalog kein Entwurf, Bestätigen, Stand, Änderung und
berichtigte Anmeldung, Sondervorauszahlung im Dezember, echter Katalog mit Quelle und bekannten Feldarten, Seiten
mit „keine Steuerberatung“.

## Verwandte Seiten

[buecher](buecher.md) · [fristen-und-kalender](fristen-und-kalender.md) · [externe-quellen](../referenz/externe-quellen.md) · [grundregeln](../referenz/grundregeln.md)
