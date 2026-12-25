---
title: Überblick und Frag Claude
type: funktion
status: entwurf
updated: 2026-12-25
code: [cockpit/ueberblick.py, cockpit/objektwerte.py, cockpit/frage.py, cockpit/ki_frage.py, cockpit/web_ueberblick.py, cockpit/templates/_chart.html, cockpit/config/ki.yaml, tests/test_frage.py, tests/test_objektwerte.py, tests/test_guards.py]
quellen: [claude-api skill python/claude-api/tool-use.md (manuelle Tool-Schleife), dataviz skill (Palette, Marken, Validator)]
---

# Überblick und Frag Claude

## Zweck

Kennzahlen je Objekt und der Verlauf der Mieteingänge aus bestätigten Daten (`/ueberblick`, Objektbericht unter
`/ueberblick/objekt/<id>`), Wertansätze und Maßnahmen als Eingabe des Eigentümers, die Personen nebeneinander
(`/ueberblick/personen`), und Fragen in eigenen Worten an ein Modell, das nur lesen kann (`/frage`).

## Ablauf

- Überblick: je Objekt Einheiten (vermietet/leer), Fläche, Soll diesen Monat, erhalten in 12 Monaten, Rückstand,
  Nettomiete je m², Bruttorendite, Instandhaltung je m² im Vorjahr; darüber ein Balkendiagramm der Mieteingänge je
  Monat mit Tabellenansicht; darunter alle laufenden Verträge mit fester Laufzeit und nächster Mietanpassung.
- Objektbericht: dasselbe für ein Objekt, dazu Instandhaltung im Vorjahr und im laufenden Jahr, Maßnahmen,
  Wertansätze (eintragen, stornieren) und die durchgerechneten Eigentümer.
- Maßnahmen (`/massnahmen`): anlegen und ändern (Titel, Einheit, Art, Status, geplant für, geplante Kosten mit
  Quelle, erledigt am); Belege desselben Objekts zuordnen und lösen.
- Personen: je Person der Anteil an den Objektwerten, die Einkünfte des Jahres und die Steuer laut Bescheid
  nebeneinander; Jahr wählbar (Vorgabe: Vorjahr).
- Frag Claude: Frage eingeben, Antwort mit Zahl der Schritte, Kosten und den benutzten Werkzeugen.

## Regeln im Code

**Überblick** (`ueberblick.objekte`, `verlauf`): Erhalten = bestätigte Zuordnungen und „eingegangen“-Antworten
(Zahltag bzw. Mietmonat). Ein Vertrag mit unklarem Soll wird genannt und nicht mitgezählt; Miete je m² nur, wo
Nettomiete und Fläche aller vermieteten Einheiten bekannt sind. Jede Zahl, die auf einem nicht bestätigten Objekt,
einer unbestätigten Einheit oder einem unbestätigten Vertrag beruht, bekommt einen Vorbehalt. Keine Schätzung.

**Wertansatz** (`objektwerte.wertansatz_neu`, `wertansatz_am`): nur vom Eigentümer, mit Stichtag, Wert über 0,
Methode (Kaufpreis, Gutachten, eigene Schätzung, sonstige) und Quelle; alles Pflicht. Es gilt der letzte nicht
stornierte Ansatz mit Stichtag bis heute. Ändern geht nur über Stornieren mit Grund und neu Eintragen. Das Cockpit
bewertet nie selbst.

**Bruttorendite**: Nettomiete der laufenden Verträge (aktuelle Bedingung) × 12, geteilt durch den Wertansatz, auf
zwei Stellen. Ist die Nettomiete eines laufenden Vertrags unklar, gibt es keine Jahresmiete und keine Rendite (mit
Vorbehalt); ohne Wertansatz steht „kein Wertansatz“.

**Instandhaltung** (`ueberblick.instandhaltung`): bezahlte Belege des Objekts im Jahr (Zahltag), deren Kategorie der
Eigentümer dem Erhaltungsaufwand zugeordnet hat (`kategorie_zeile`, [jahreserklaerungen](jahreserklaerungen.md)), ohne abziehbare
Vorsteuer; je m² über die Fläche aller Einheiten. Nicht gezählt und genannt: Belege ohne Zahltag (nach Rechnungsjahr),
Kategorien ohne Zuordnung, Belege mit offenem Vorsteuer-Abzug. Die Art einer Maßnahme spielt dafür keine Rolle.

**Laufzeit und Anpassung** (`_rest_monate`, `naechste_anpassung`): Ende der festen Laufzeit (`vertrag.ende`) und
volle Monate bis dahin; ohne Enddatum „kein Enddatum eingetragen“. Nächste Anpassung: die nächste künftige
Vertragsbedingung (mit Betrag, „unbestätigt“, wenn sie es ist), sonst laut Anpassungsklausel; eine Indexmiete wird
nicht berechnet.

**Maßnahmen** (`objektwerte.massnahme_neu`, `massnahme_aendern`): geplante Kosten nur mit Quelle; „erledigt“ nur mit
Datum; eine Einheit muss zum Objekt gehören; „geplant für“ als JJJJ oder JJJJ-MM. Ist-Kosten sind die zugeordneten
Belege (brutto; ohne abziehbare Vorsteuer nur, wenn bei allen der Abzug entschieden und gebucht ist). Zuordnen nur
Belege desselben Objekts, die noch keiner Maßnahme gehören; das Objekt wechseln erst nach dem Lösen der Belege.

**Personen** (`ueberblick.personen`): Anteil je Objekt aus `stammdaten.anteile` (durchgerechnet über Gesellschaften)
× Wertansatz; fehlt Anteil oder Wertansatz, ist die Summe als unvollständig markiert. Darlehen kennt das Cockpit
nicht. Einkünfte aus `erklaerungen.person_uebersicht`. Steuer: die Angabe `est_festgesetzt` des Eigentümers aus dem
Bescheid (nur für Personen, nicht Teil eines Arbeitsblatts); das Cockpit rechnet keine Einkommensteuer.

**Diagramm** (`balken`, `_chart.html`): vom Server als SVG gerendert, ohne JavaScript; eine Reihe in der Farbe
`--series` (`#257de0` hell, `#338ced` dunkel, mit dem Validator der dataviz-Skill gegen beide Kartenflächen
geprüft); dünne Balken (höchstens 24 px), oben gerundet, unten auf der Grundlinie; drei zurückhaltende Gitterlinien;
Tooltip je Balken über `<title>` (nativ); Tabelle unter dem Diagramm. Keine Inline-Styles (CSP).

**Frag Claude** (`frage.fragen`):
- Nur mit KI-Freigabe (F7) und API-Schlüssel; höchstens `max_runden` Modellschritte und `budget_usd` je Frage
  (`config/ki.yaml`, `frage`); jeder Schritt in `ki_lauf` mit Kosten (`zweck = frage`).
- Sechs lesende Werkzeuge: `objekte_und_vertraege`, `mieten_je_monat`, `buchungen_jahr`, `fristen`,
  `offene_punkte`, `kennzahlen` (Wertansatz, Jahresmiete, Rendite, Instandhaltung, Laufzeiten, Maßnahmen). Sie laufen
  auf einer Verbindung mit `mode=ro` und `PRAGMA query_only=ON`; ein Schreibversuch scheitert in SQLite. Die Bücher
  werden vorher auf der schreibenden Verbindung abgeleitet. Sie
  liefern berechnete Werte, nie Dokumenttext.
- Die API-Seite (`ki_frage.ClaudeFrage`) gibt genau diese Werkzeuge mit (keine Server-Werkzeuge, kein MCP),
  fragt mit adaptivem Denken und gibt den Assistenten-Zug unverändert zurück (manuelle Schleife wie in der
  SDK-Doku; die Parameter prüft ein Test gegen das installierte SDK).
- Zahlenprüfung (`unbelegte_zahlen`): Jede Zahl der Antwort muss mit denselben Ziffern in einem Werkzeug-Ergebnis
  oder in der Frage stehen; sonst wird die Antwort zu „Steht nicht in den Daten.“ und die verworfene Antwort ist
  einsehbar. Gerundete Zahlen gelten damit als unbelegt. Verglichen werden nur die
  Ziffern ohne Punkt und Komma (`_kanon`); ob eine Zahl zum richtigen Ding gehört, prüft der Code nicht.
- Ablehnung, abgeschnittene Antwort und zu viele Schritte werden als solche gemeldet.

## Daten

Liest Stammdaten, Verträge, Zuordnungen, Buchungen, Fristen, Prüfpunkte. Schreibt `wertansatz` (anlegen, stornieren),
`massnahme` (anlegen, ändern), `beleg.massnahme_id`, `steuer_angabe` mit `est_festgesetzt`, jeweils mit
Protokolleintrag (Migration 13, [datenbank](../system/datenbank.md)); Frag Claude schreibt nur `ki_lauf` (eigene Verbindung).

## Grenzen und offene Punkte

- Darlehen und Zinsbindung, Zahlungspünktlichkeit je Mieter: nicht gebaut. Die Marktspanne je m² steht unter [markt](markt.md).
- Die Instandhaltung je m² nutzt die Fläche aller Einheiten, auch leerer.
- Die Frage-Funktion ist nur mit dem nachgebauten Modell getestet; der Prüfschritt (zehn echte Fragen, zwei ohne
  Antwort in den Daten; drei Kennzahlen von Hand) steht aus. Siehe [backlog](../../backlog.md).

## Tests

`tests/test_objektwerte.py`: Wertansatz mit Pflichtfeldern, Storno statt Änderung, letzter bis heute; Rendite nur mit
Wert und bekannten Mieten; Restlaufzeit und nächste Anpassung (Staffel, Index, keine); Instandhaltung nur bezahlt,
zugeordnet und mit entschiedener Vorsteuer; Maßnahmen mit Quelle, Belegzuordnung nur im selben Objekt; Personen
durchgerechnet, unvollständige Summe markiert, Steuer nur für Personen; Werkzeug `kennzahlen` auf der
schreibgeschützten Verbindung; Seiten.
`tests/test_frage.py`: belegte Antwort, unbelegte Zahl, Schreibversuch scheitert, jedes Werkzeug ohne Dokumenttext,
Ablehnung und Rundenlimit, Freigabe, SDK-Parameter, Kennzahlen mit Vorbehalten, Diagramm, Seiten.
`tests/test_guards.py`: nur die sechs lesenden Werkzeuge, nur `ki.py` und `ki_frage.py` importieren das SDK.

## Verwandte Seiten

[mietkontrolle](mietkontrolle.md) · [buecher](buecher.md) · [jahreserklaerungen](jahreserklaerungen.md) · [ki-stufen-und-kosten](ki-stufen-und-kosten.md) · [stammdaten](stammdaten.md) · [grundregeln](../referenz/grundregeln.md)
