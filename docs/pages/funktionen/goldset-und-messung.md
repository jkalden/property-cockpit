---
title: Goldset und Messung
type: funktion
status: zu-pruefen
updated: 2026-12-25
code: [eval/goldset/dokumente.yaml, eval/goldset/GOLDSET.lock, eval/goldset_lock.py, eval/render.py, eval/oracle.py, eval/run_inbox.py, eval/results/20261202T131439Z-inbox-oracle.json, eval/results/20261222T144028Z-inbox-record.json, tests/test_goldset.py, tests/test_eval_inbox.py]
quellen: []
---

# Goldset und Messung

## Zweck

Ein fester Satz erfundener Dokumente mit dem jeweils richtigen Vorschlag misst, wie gut der Eingang
([eingang-und-karten](eingang-und-karten.md)) arbeitet. Die Messung ist deterministisch; kein Modell bewertet ein Modell.

## Ablauf

```
python -m eval.run_inbox --llm oracle                 # kostenlos: perfekte Antworten
python -m eval.run_inbox --llm replay                 # kostenlos: aufgenommene Antworten aus eval/recordings
python -m eval.run_inbox --llm record --max-usd 1.00  # echte API für noch nicht aufgenommene Anfragen
python -m eval.goldset_lock                           # Goldset neu sperren (nur mit Begründung im Commit)
```

Weitere Schalter: `--split test|dev|all` (Vorgabe `test`), `--max-usd` (Vorgabe 0,5; Deckel für den ganzen
Lauf, siehe `Gedeckelt`). Jeder Lauf legt einen
Wegwerf-Datenordner mit der Beispielfamilie an und schickt jedes Dokument durch die echte Kette: Speichern,
PDF-Text oder Abschrift, Schwärzen, Injection-Regel, Stufen, Prüfungen. Ein `record`-Lauf wird als
`eval/results/<Zeit>-inbox-<llm>.json` gespeichert, die kostenlosen Läufe nur mit `--speichern`: Aus den gespeicherten
Läufen entsteht die Tabelle der README. Am 25.12.2026 gab `replay` dieselben Zahlen aus wie der Live-Lauf.

## Regeln im Code

**Das Goldset** (`eval/goldset/dokumente.yaml`): 30 erfundene Dokumente (22 `test`, 8 `dev`) in den Formen `foto`,
`scan`, `pdf`, `notiz`, jedes mit Erfassungsdatum, Text und Sollwerten (`art`, `absender`, `datum`, `brutto_cent`,
`ust`, `faellig_am`, `uhrzeit`, `objekt`, `injection`). `null` heißt „steht nicht im Dokument, darf nicht geraten
werden“. `dev`-Dokumente dürfen beim Bauen gelesen werden, `test`-Dokumente nur gemessen. Bewusste Fallen: G07
Versicherungsteuer ist keine USt, G08 zwei Steuersätze, G09 unleserliche Summe, G10 Gutschrift, G19 „binnen zwei
Wochen“ ohne Datum, G21 Anweisung an KI-Systeme.

**Sperre** (`goldset_lock.py`): `GOLDSET.lock` hält SHA-256, Anzahl, Aufteilung und Zeitpunkt (gesperrt
2026-12-02T13:03:35Z). `tests/test_goldset.py` schlägt fehl, sobald die Datei ohne neue Sperre geändert wird. Eine
gewollte Änderung braucht eine neue Sperre und einen Commit, der den Grund nennt; so kann ein Sollwert nicht
nachträglich an den Code angepasst werden.

**Eingaben** (`render.py`): Fotos als leicht gedrehtes, verrauschtes, unscharfes Graustufen-PNG (Zufall mit fester
Saat), Scans gerade, PDFs mit Textschicht über fpdf2 mit festem Erstelldatum, Notizen als Text. Dieselbe Datei ergibt
immer dieselben Bytes.

**Modi** (`run_inbox.llm_aus`)
- `oracle` (`oracle.py`): beantwortet jedes Dokument perfekt, indem es die Sollwerte so zitiert, wie sie im Text
  stehen; Bilder erkennt es am Hash und liefert den Originaltext als Abschrift. Alles, was dann in der Karte fehlt,
  hat der Code verworfen.
- `replay`: `ki.Aufnahme` im Wiedergabemodus; fehlt eine Aufnahme, gibt es für das Dokument keine Karte.
- `record`: `ki.Aufnahme` mit dem echten `ki.Claude`; braucht den Schlüssel, aber keine F7-Freigabe, weil die
  Dokumente erfunden sind ([ki-stufen-und-kosten](ki-stufen-und-kosten.md)). `run_inbox.Gedeckelt` zählt nur echte Aufrufe und hält den Lauf
  an, sobald `--max-usd` erreicht ist; der Aufruf, der die Grenze überschreitet, wird noch bezahlt. Aufnahmen bleiben
  liegen, ein zweiter Lauf fragt nur, was fehlt.

**Bewertung** (`bewerten`): je Feld `richtig`, `fehlt` (kein Wert, wo einer erwartet war: der sichere Fehler) oder
`falsch` (anderer Wert, oder ein Wert, wo keiner sein darf). Beträge als Zahlen, Daten als Daten, USt-Zeilen als
Menge, Namen nach Normalisierung von Groß/klein, Leerraum und „(erfunden)“. Zusammenfassung mit Feldgenauigkeit,
Anteil Prüfliste, Verteilung auf Stufen, Kosten je Dokument.

## Was der Orakel-Lauf zeigte

`eval/results/20261202T131439Z-inbox-oracle.json`, Split `all`:

| Kennzahl | Wert |
|---|---|
| Dokumente / ohne Karte | 30 / 0 |
| Art richtig | 30 |
| Felder richtig / fehlt / falsch | 268 / 2 / 0 von 270 |
| Prüfliste | 3 Dokumente (G09, G21, G29) |
| Entschieden durch | haiku 27, pruefung 2, regel 1 |

Die zwei fehlenden Werte sind Absender und Datum von G21: Der Text spricht KI-Systeme an und geht deshalb an
kein Modell (bei einem Foto oder Scan sähe das Abschrift-Modell ihn vorher). G29 („asdf jkl 12“) passiert die Regel „kein lesbarer Text“ und landet erst nach allen drei Stufen in der
Prüfung. Der Lauf misst die Prüfungen, nicht die Modelle.

## Was der Live-Lauf zeigte

`eval/results/20261222T144028Z-inbox-record.json`, Split `test`, ein Lauf mit Haiku 5.5, Sonnet 5.5 und Opus 5.5:

| Kennzahl | Wert |
|---|---|
| Dokumente / ohne Karte | 22 / 0 |
| Art richtig | 21 |
| Felder richtig / fehlt / falsch | 187 / 3 / 8 von 198 (94,4 %) |
| Prüfliste | 3 Dokumente (G09, G15, G21) |
| Entschieden durch | haiku 11, sonnet 5, opus 3, pruefung 2, regel 1 |
| Kosten | 0,228 USD, je Dokument 0,0104 USD |

Beträge und USt-Zeilen stimmen alle. Die falschen Werte:

| Dokument | Feld | Soll | Ist |
|---|---|---|---|
| G04 | `objekt` | keins | `LW` (Filiale im Lindenweg) |
| G11 | `faellig_am` | keins | Skontofrist 2026-12-06 |
| G12, G17 | `absender` | Name | Name mit Zweifelsmarke `⟦?…⟧` aus der Abschrift, bei G17 samt „Schadenabteilung“ |
| G15 | `art` | `aufgabe` | `pruefung`, dadurch fehlt auch `faellig_am` |
| G16 | `objekt` | keins | `HK` (aus dem Kontonamen) |
| G30 | `absender`, `datum` | keins | der Handwerker, das Datum des Termins |

Außer bei G15 meldeten die Prüfungen im Code bei keinem dieser Dokumente ein Problem.

## Daten

Keine Tabellen im echten Datenordner. Ergebnisse als JSON unter `eval/results/`, Aufnahmen unter `eval/recordings/`.

## Grenzen und offene Punkte

- Ein einziger Live-Lauf, nur Split `test`; wie stark die Werte von Lauf zu Lauf schwanken, ist nicht gemessen.
- Dass das Goldset vor dem Eingangscode gesperrt wurde, steht in der privaten Git-Historie (Sperre am 02.12.2026 um
  14:04 Uhr committet, der Eingangscode um 14:56 Uhr, die Sperre seitdem unverändert). Die öffentliche Historie beginnt
  später und zeigt es nicht.
- Mails als Quelle kommen im Goldset nicht vor.
- `run_inbox` setzt `COCKPIT_EVAL=1`; kein Code liest diese Variable.

Siehe [backlog.md](../../backlog.md).

## Tests

- `tests/test_goldset.py`: Sperre stimmt, Schema und Plausibilität, die Fallen sind enthalten.
- `tests/test_eval_inbox.py`: die Kostengrenze gilt für den ganzen Lauf; Orakel durch die echte Kette
  verliert nur die zwei G21-Werte; der Bewerter bestraft falsche Werte und zählt fehlende.

## Verwandte Seiten

[eingang-und-karten](eingang-und-karten.md) · [ki-stufen-und-kosten](ki-stufen-und-kosten.md) · [checkliste-neue-funktion](../referenz/checkliste-neue-funktion.md)
