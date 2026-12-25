---
title: Bücher
type: funktion
status: stabil
updated: 2026-12-24
code: [cockpit/buecher.py, cockpit/app.py, cockpit/web_buecher.py, cockpit/templates/buecher.html, cockpit/templates/buecher_beleg.html, cockpit/db.py, tests/test_buecher.py]
quellen: []
---

# Bücher

## Zweck

Einnahmen und Ausgaben je Rechtsträger, abgeleitet aus dem, was der Eigentümer schon bestätigt hat: Mietzahlungen,
Ja/Nein-Antworten und angenommene Belege. Die Buchungen tragen die Umsatzsteuer bzw. Vorsteuer und sind die
Grundlage der Voranmeldung ([ustva](ustva.md)).

## Ablauf

1. Seite `/buecher`: Liste der Buchungen, Filter nach Rechtsträger, auf Wunsch mit stornierten. Oben die offenen
   Fragen. Der Aufruf liest nur.
2. Beleg mit offener Vorsteuer: `/buecher/beleg/{id}` zeigt Beleg, aktuelle Buchung und frühere Antworten. Der
   Eigentümer trägt einen Prozentsatz mit Begründung ein (`POST …/vorsteuer`), danach wird neu abgeleitet.
3. Fragen erscheinen auch auf der Prüfliste.

## Regeln im Code

**Quellen** (`soll_buchungen`), nur Bestätigtes:
- bestätigte, nicht stornierte Zuordnung einer Kontozeile zu Vertrag und Monat ([mietkontrolle](mietkontrolle.md)): Einnahme am
  Buchungstag, `datum_art = zahlung`, Quelle `miete`;
- Antwort „eingegangen“ oder „teilweise“ für einen Vertrag ohne Kontoimport: Einnahme für den Mietmonat ohne
  Zahlungstag (`datum_art = mietmonat`, Quelle `miete_abfrage`). Betrag: der Teilbetrag oder das Soll des Monats; ist
  das Soll unklar, entsteht keine Buchung, sondern eine Frage;
- nicht stornierter Beleg aus dem [eingang-und-karten](eingang-und-karten.md): Ausgabe (bei Gutschrift Einnahme) zum Zahltag
  (`datum_art = zahlung`), sobald du ihn eingetragen oder einen passenden Kontoumsatz gewählt hast
  (`zahlung_setzen`, Vorschläge aus `zahlung_kandidaten`: gleicher Betrag, Konto des Rechtsträgers, 30 Tage vor bis
  120 Tage nach der Rechnung); bis dahin zum Rechnungsdatum (`datum_art = rechnung`). Das Rechnungsdatum steht immer
  in `rechnungsdatum`; danach geht die Vorsteuer in die [ustva](ustva.md). Ein gewählter Kontoumsatz gilt danach als „keine
  Miete“ (Zahlung zu Beleg n).

**Vorzeichen**: aus Sicht der Kasse des Rechtsträgers. Einnahme positiv, Ausgabe negativ, für Brutto, Netto und
Steuer gleich. `vst_abziehbar_cent` ist die abziehbare Vorsteuer, wie sie in die Anmeldung geht: positiv bei einer
Rechnung, negativ bei einer Gutschrift.

**Wann abgeleitet wird**: Die App gleicht die Buchungen beim Start und nach jeder schreibenden Anfrage (POST) mit ihren
Quellen ab, an einer Stelle (`guard` in `cockpit/app.py`). Seitenaufrufe (GET) schreiben keine Buchungen. Wer Quellen
an der App vorbei ändert (Skript, Test), ruft `ableiten` selbst auf.

**Nie ändern, nur stornieren und ersetzen** (`ableiten`): Jede Buchung hat einen Schlüssel (`miete:<id>`,
`abfrage:<vertrag>:<monat>`, `beleg:<id>`). Fällt die Quelle weg, wird die Buchung mit „Quelle storniert oder
zurückgenommen“ storniert. Ändert sich ein Feld, wird die alte mit „Quelle geändert“ storniert und eine neue
geschrieben, auf die `ersetzt_durch` zeigt. Ein zweiter Lauf ohne Änderung tut nichts. Ein eindeutiger Index lässt je
Schlüssel nur eine aktive Buchung zu.

**USt der Miete** (`_miete`): aus der Vertragsbedingung, die am Ersten des Mietmonats gilt.
- `ja`: 19 % im Betrag enthalten; Netto = Brutto / 1,19 kaufmännisch auf Cent gerundet, Steuer = Brutto − Netto
  (`aufteilen`). Beispiel aus den Tests: HK-RAD zahlt 2.082,50 €, gebucht als 1.750,00 € netto und 332,50 € USt.
- `nein`: steuerfreie Vermietung (`frei_4_12`), Netto = Brutto.
- `unklar`: Steuer `unklar`, kein Netto; die Voranmeldung des Zeitraums stoppt, bis es beantwortet ist.

**Vorsteuer aus Belegen** (`_vst_regel`), entschieden nur, wo nichts abzuwägen ist:
- Kein Rechtsträger am Beleg: Steuer `unklar`, Frage „Rechtsträger fehlt“. Keine USt-Zeile: Steuer `ohne`.
- Der Eigentümer hat einen Anteil eingetragen: dieser gilt (`anteil`, der letzte Eintrag zählt).
- Alle Steuerkonten des Rechtsträgers geben keine Anmeldungen ab (`ust_zeitraum = keiner`): `keine`.
- Zeitraum unbekannt (kein Steuerkonto oder nur `unklar`): `frage`.
- Kein Objekt am Beleg, Objekt ohne Einheiten: `frage`.
- Alle Einheiten des Objekts am Belegdatum mit USt-Option `ja`: `voll`; alle `nein`: `keine`.
- Alles andere (gemischtes Objekt, unklare Option): `frage` mit „Anteil bitte selbst festlegen“.

**Anteil des Eigentümers** (`vorsteuer_anteil`): 0 bis 100 mit höchstens zwei Nachkommastellen und Pflicht-Begründung;
abziehbar = Vorsteuer × Prozent, auf Cent gerundet. Protokoll `vorsteuer_anteil` mit Wert und Grund.

**Beleg stornieren** (`beleg_stornieren`, `POST /buecher/beleg/{id}/storno`): nur mit Grund. Der Beleg bleibt mit
`storniert_am` und `storno_grund` stehen, seine Buchung wird storniert, ein als Zahlung gewählter Kontoumsatz ist wieder
frei, und die Karte ist im Eingang wieder offen. Steckt der Beleg in der aktuellen Fassung einer bestätigten oder
übermittelten Voranmeldung (`ustva.faelle_mit_beleg`), nennt die Belegseite sie; berichtigen entscheidet der Eigentümer.

**Was nicht aufgeteilt wird**: Das Cockpit teilt Vorsteuer nie selbst nach Fläche, Umsatz oder Einheit auf, auch
nicht bei einem Objekt mit gemischten Einheiten. Ein Beleg mit mehreren Steuersätzen wird eine Buchung ohne
`ust_satz`. Buchungen enthalten außer Aussteller und Kategorie keinen Freitext aus dem Dokument.

**Offene Fragen** (`fragen`): Zahlung bestätigt, aber Höhe unklar; Beleg mit Vorsteuer-Frage oder ohne Rechtsträger;
Miete mit unklarer USt; Steuerkonto mit monatlicher oder vierteljährlicher Anmeldung, aber ohne Soll/Ist-Angabe.

## Daten

`buchung` (Schlüssel, Rechtsträger, Objekt, Art, Datum und `datum_art`, Brutto/Netto/USt, `ust_satz`, `steuer`,
`vst_abziehbar_cent`, `vst_regel`, Quelle, Mietmonat, Vertrag, Storno mit Grund, `ersetzt_durch`),
`vorsteuer_anteil`, `steuerkonto.versteuerung`, `buchung.rechnungsdatum`, `beleg.bezahlt_am`,
`beleg.bezahlt_umsatz_id`. Protokoll: `buchungen` (Anzahl neu/storniert), `vorsteuer_anteil`, `beleg_bezahlt`,
`beleg_storno`.

## Grenzen und offene Punkte

- Ohne eingetragenen Zahltag steht eine Ausgabe auf dem Rechnungsdatum; für die [jahreserklaerungen](jahreserklaerungen.md) zählt sie
  dann nicht, sondern ist ein offener Punkt.
- Der Hinweis nach einem Belegstorno nennt nur Voranmeldungen, keine bestätigten Arbeitsblätter der
  [jahreserklaerungen](jahreserklaerungen.md); dort zeigt erst das Blatt selbst, dass sich die Zahlen geändert haben.
- 7 % USt entsteht aus Mieten nie (`ust7` ist im Schema, wird aber von keiner Quelle erzeugt).

Siehe [backlog.md](../../backlog.md).

## Tests

`tests/test_buecher.py`: Mietzahlung mit enthaltener USt, Storno ohne Ändern und idempotent, Vorsteuer voll, keine
oder Frage (nie aufgeteilt), Anteil mit Begründung, Zahlung von Hand ohne Zahltag, Seiten, Seitenaufrufe schreiben nichts, Belegstorno, kein Dokumenttext in
Buchungen.

## Verwandte Seiten

[ustva](ustva.md) · [mietkontrolle](mietkontrolle.md) · [eingang-und-karten](eingang-und-karten.md) · [stammdaten](stammdaten.md) · [grundregeln](../referenz/grundregeln.md)
