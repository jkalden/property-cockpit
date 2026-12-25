---
title: Mietkontrolle
type: funktion
status: zu-pruefen
updated: 2026-12-25
code: [cockpit/mieten.py, cockpit/web_mieten.py, cockpit/templates/mieten.html, cockpit/templates/umsatz.html, tests/test_mieten.py]
quellen: []
---

# Mietkontrolle

## Zweck

Die Mietkontrolle zeigt je Vertrag und Monat, was eingehen soll (Soll) und was eingegangen ist (Ist). Regeln schlagen
nur eindeutige Zuordnungen von Kontoumsätzen vor. Zählen tut eine Zahlung erst, wenn der Eigentümer sie bestätigt hat.
Für Konten ohne Import beantwortet er je Monat eine Ja/Nein-Frage.

## Ablauf

- **/mieten**, ganz oben: „Vorschläge zum Bestätigen“ mit Buchung, Auftraggeber, Betrag, Vertrag, Monat und Grund.
  Je Zeile **bestätigen** oder **anders** (öffnet den Umsatz), dazu **Alle bestätigen**.
- **Monate**: eine Matrix Vertrag × Monat (Vorgabe 6, wählbar 3 bis 24) mit Status und Rückstand. Bei Abfrage-Verträgen
  stehen in der Zelle die Knöpfe **ja** und **nein**, nach der Antwort ein Knopf **ändern** (setzt zurück).
- **Nicht zugeordnete Eingänge**: offene Gutschriften mit dem Grund, warum es keinen Vorschlag gibt. Dazu der Link
  **zuordnen**.
- **/mieten/umsatz/<id>**: die Zuordnungen des Umsatzes mit **stornieren** (Grund nötig). Eine Hand-Zuordnung
  (Vertrag, Monat, Betrag) lässt sich mehrmals machen, bis der Rest 0 ist. Dazu **Als „keine Miete“ ablegen** (Grund
  nötig).
- **/betrieb**: „Mieten prüfen ab“ (JJJJ-MM). Der CSV-Import unter /mieten/import steht in [csv-import](csv-import.md).

## Regeln im Code

**Soll** (`mieten.soll()` in cockpit/mieten.py): Grundlage ist die Vertragsbedingung, die am 1. des Monats gilt
(`vertraege.bedingung_am()`). Das Soll ist Nettomiete plus Nebenkosten. Bei `ust = ja` kommen 19 % auf beide hinzu,
kaufmännisch auf Cent gerundet. Fehlt die Bedingung oder ist Nettomiete, Nebenkosten oder USt unklar, gibt es kein
Soll, sondern einen Grund („Nebenkosten unklar (0 eintragen, wenn keine vereinbart sind)“). Es wird nicht geschätzt.
Beispiel: HK-RAD, (1.500,00 + 250,00) × 1,19 = 2.082,50 €; HK-WHG ohne USt 900,00 €.

**Fälligkeit** (`mieten.faellig_am()`): der `faellig_tag` der Bedingung, gekappt auf das Monatsende; ohne ihn der letzte
Tag des Monats. Eine Wochenend- oder Feiertagsverschiebung gibt es hier nicht.

**Ist** (`mieten.ist()`): die Summe der Zuordnungen zu Vertrag und Monat, die nicht storniert und bestätigt sind.
`mieten.zuordnen()` schreibt jede Zuordnung sofort mit `bestaetigt_am`. Vorschläge werden nicht gespeichert, sondern bei
jedem Seitenaufruf neu berechnet.

**Zellstatus** (`mieten.zelle()`): `ausserhalb` (Vertrag läuft nicht oder Monat vor `mieten_ab`), `bezahlt`,
`teilweise`, `ueberzahlt`, `offen`, `nicht_faellig` (heute ≤ Fälligkeit, nichts da) und `soll_unklar`. Bei
Abfrage-Verträgen kommen `abfrage`, `eingegangen`, `nicht_eingegangen` und `teilweise` hinzu. Der Rückstand summiert
die positiven Differenzen von `offen`, `teilweise` und `nicht_eingegangen`.

**Modus** (`mieten.modus()`): `import`, wenn das Konto des Vertrags `zugriff` csv oder fints hat. Sonst `abfrage`, also
bei manuell, unklar oder ohne Konto. Beispiel: LW-PHYSIO auf „Mietkonto Lindenweg“ (manuell) wird abgefragt.

**Vorschläge** (`mieten.vorschlaege()`) gibt es nur für Import-Verträge, deren Konto das Konto des Umsatzes ist, und nur
für ganz unzugeordnete Gutschriften:

1. **Zahler bekannt**: Die IBAN des Auftraggebers kam schon in einer bestätigten, nicht stornierten Zuordnung zu diesem
   Vertrag vor (`mieten.bekannte_ibans()`), oder alle Wörter des Mieternamens stehen im Auftraggeber. Verglichen wird
   normalisiert (`mieten._norm()`: klein, ohne Akzente, ohne „(erfunden)“/„(demo)“).
2. **Monat**: Infrage kommen Vormonat und Buchungsmonat, der Folgemonat nur, wenn der Verwendungszweck genau ihn nennt
   (`mieten.zweck_monat()` erkennt „11/2026“, „11.2026“, „2026-11“, nur bei genau einem Treffer). Der genannte Monat
   wird zuerst geprüft, danach der älteste offene. Der Grundtext lautet dann „ältester offener Monat“. Nur Monate mit Status `offen` oder `nicht_faellig` zählen, also nie solche vor `mieten_ab`.
3. **Betrag genau gleich Soll** dieses Monats.
4. **Eindeutig**: Passen zwei Verträge, gibt es keinen Vorschlag („mehrdeutig: …“). Innerhalb eines Laufs bekommt
   jedes Paar aus Vertrag und Monat höchstens einen Vorschlag.

Alles andere bleibt offen mit Grund: teilweise zugeordnet, Auftraggeber unbekannt, Betrag ≠ Soll, Sammelzahlung.

- **Bestätigen** (`POST /mieten/vorschlag`): übernimmt die Werte aus dem Formular mit `quelle = regel`. **Alle
  bestätigen** (`POST /mieten/vorschlaege-alle`) rechnet die Vorschläge auf dem Server neu und bestätigt alle.
- **Hand-Zuordnung** (`mieten.zuordnen()`): Betrag > 0, höchstens der noch nicht zugeordnete Rest, nicht bei „keine
  Miete“. Ist eine Zahlung einmal bestätigt, gilt ihre IBAN als bekannt für spätere Vorschläge.
- **Storno** (`mieten.storno()`): nur mit Grund. Die Zeile bleibt mit `storniert_am` stehen, der Umsatz ist wieder
  offen.
- **Keine Miete** (`mieten.ignorieren()`): nur mit Grund und nur, solange nichts zugeordnet ist. Lastschriften und
  andere Abgänge (Betrag ≤ 0) erscheinen nie als offen. Zurücknehmen (`mieten.ignorieren_zuruecknehmen()`) geht auf der
  Umsatzseite, ebenfalls nur mit Grund; der alte Grund bleibt im Protokoll. Ist der Umsatz die Zahlung zu einem Beleg,
  wird die Rücknahme abgelehnt. Die letzten 50 abgelegten Eingänge stehen auf /mieten zum Aufklappen.
- **Ja/Nein** (`mieten.abfrage()`): `eingegangen` zählt das volle Soll, `nicht_eingegangen` zählt 0, `teilweise` braucht
  einen Betrag, `zuruecksetzen` löscht die Antwort.
- **mieten_ab** (`mieten.verfolgt_ab()`): Einstellung `mieten_ab`. Ohne sie gilt der Monat von `fristen.verfolgt_ab()`,
  siehe [fristen-und-kalender](fristen-und-kalender.md). Monate davor werden nicht beurteilt. Ohne ihre Kontoumsätze sähe jeder unbezahlt aus,
  und die erste echte Zahlung landete im falschen Monat.
- **Hinweise** (`mieten.hinweise()`, auf Startseite und Prüfliste):
  - Anzahl wartender Vorschläge und Anzahl offener Eingänge ohne Vorschlag.
  - Für die letzten drei Monate: nicht eingegangen, nur teilweise (Fehlbetrag), überzahlt, bitte bestätigen, Soll
    unklar.
  - Monate mit wartendem Vorschlag gelten nicht als unbezahlt.
- **Nie**: keine Zuordnung ohne Klick des Eigentümers, kein geschätztes Soll, keine Vorauszahlung in einen nicht
  genannten Folgemonat.

## Daten

- `zuordnung` (umsatz_id, vertrag_id, monat, betrag_cent > 0, quelle `regel|hand`, bestaetigt_am, storniert_am,
  storno_grund).
- `soll_bestaetigung` (vertrag_id, monat, status, betrag_cent, notiz): eine Zeile je Vertrag und Monat.
- `umsatz.ignoriert_grund` für „keine Miete“. `settings.mieten_ab`. Jede Aktion geht ins `protokoll`.
- Gelesen werden `umsatz` (aus [csv-import](csv-import.md) oder [bank-fints](bank-fints.md)), `vertrag`, `vertragsbedingung`, `konto`, `partei`.
- `cockpit/buecher.py` leitet aus bestätigten Zuordnungen und Abfrage-Antworten Buchungen ab
  ([buecher](buecher.md)).

## Grenzen und offene Punkte

Siehe [backlog](../../backlog.md).

- Für Teilzahlungen bei Abfrage-Konten gibt es kein Formular, die Seite sagt das. `teilweise` ist nur über einen
  direkten POST an /mieten/abfrage erreichbar.
- Nennt der Verwendungszweck einen Monat außerhalb von Vormonat, Buchungs- und Folgemonat, wird der Name übergangen.
  Die Zahlung kann dann für einen anderen offenen Monat vorgeschlagen werden.
- „Ältester offener Monat“ ist eine Regel des Cockpits; ob sie der Tilgungsreihenfolge des § 366 Abs. 2 BGB
  entspricht, ist nicht am Gesetz geprüft. Ältere Rückstände als der Vormonat bleiben außerhalb des Fensters.
- „Bestätigen“ prüft nicht, ob der Vorschlag noch gilt. „Alle bestätigen“ bestätigt die neu berechnete Liste, nicht
  sicher genau die angezeigte.
- Eine Hand-Zuordnung in einen Monat vor `mieten_ab` ist möglich, wird dort aber als `ausserhalb` nicht angezeigt.
- Nur ein USt-Satz (19 %). Eine Bedingungsänderung zur Monatsmitte wirkt erst ab dem Folgemonat.

## Tests

`tests/test_mieten.py`:

- Soll mit und ohne USt, unklare Nebenkosten; Monate vor `mieten_ab` als `ausserhalb`.
- Vorschläge nur in eindeutigen Fällen, nichts zählt vor der Bestätigung.
- Teilzahlung, Rest-Grenze, gelernte IBAN.
- Hinweise nennen vorgeschlagene Monate nicht unbezahlt.
- Storno mit Grund, „keine Miete“ und die Rücknahme.
- Ja/Nein mit teilweise und zurücksetzen, Monat im Zweck.
- Kein Vorschlag in einen nicht verfolgten Monat.
- Seiten einschließlich „Alle bestätigen“ und `mieten_ab`.
- In derselben Datei: Parser und Import-Seiten, siehe [csv-import](csv-import.md).

## Verwandte Seiten

- [vertraege-und-lease-desk](vertraege-und-lease-desk.md): Vertragsbedingungen und Mietkonto des Vertrags.
- [csv-import](csv-import.md), [bank-fints](bank-fints.md): woher die Umsätze kommen.
- [stammdaten](stammdaten.md): Konten (`zugriff`), Parteien, Prüfliste.
- [fristen-und-kalender](fristen-und-kalender.md): Start der Verfolgung, Mietstufen als Info.
