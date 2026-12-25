# docs/ – Regeln der Projektdoku

Diese Datei ist die Verfassung für alles unter `docs/`. Wer Seiten anlegt, ändert oder prüft, liest sie vorher ganz.
Vorbild ist das LLM-Wiki-Muster: eine dauerhafte, vom Modell gepflegte Wissensbasis, die bei jeder Änderung am Code
nachgezogen wird, statt bei jeder Frage neu aus dem Code abgeleitet zu werden.

## Die drei Ebenen

| Ebene | liegt in | schreibt | veränderlich |
|---|---|---|---|
| **Wahrheit** | der Code (`cockpit/`, `tests/`, `eval/`, `deploy/`), die Git-Historie, die Quellen in `notes/` | Code und Commits | wie der Code |
| **Doku** | `docs/pages/` | das Modell, beim Bauen | wird bei jeder Änderung nachgezogen |
| **Regeln** | `docs/CLAUDE.md` (diese Datei) | du und das Modell gemeinsam | wenn sich zeigt, was nicht passt |

**Code schlägt Doku.** Eine Seite beschreibt, was der Code tut. Widerspricht sie ihm, ist die Seite falsch; sie wird
korrigiert und die Korrektur in `log.md` vermerkt. Aussagen über Verhalten werden am Code geprüft, nicht aus
Commit-Nachrichten oder dem Gedächtnis übernommen.

## Was hier NICHT hinein darf

Alles in `docs/` erscheint auch in der öffentlichen Demo `property-cockpit`. Hier stehen deshalb **keine echten Namen, Anschriften,
Beträge, Steuernummern, IBANs oder Dokumente** und nichts aus dem privaten Plan, das echte Verhältnisse beschreibt.
Beispiele nur mit der erfundenen Familie aus `cockpit/samples/familie.yaml`. Echtes und Persönliches gehört in den
privaten Notizordner außerhalb jedes Repos. `tests/test_guards.py` prüft Mail-Adressen, IBANs und Steuernummern
auch in `docs/`.

## Ordner

```
docs/
  CLAUDE.md          diese Datei
  index.md           Katalog aller Seiten (nach Ordner, darin alphabetisch)
  log.md             chronologisch, nur anhängen: Meilensteine, Entscheidungen, Doku-Läufe
  backlog.md         offene Punkte: ungeprüfte Annahmen, Lücken, Widersprüche, jeweils mit nächstem Schritt
  pages/
    system/          Fundament und Querschnitt: Architektur, Sicherheit, Datenordner, Datenbank, Backup, Abläufe
    funktionen/      je eine Funktion des Cockpits, wie sie gebaut ist (Mieten, Eingang, Bank, UStVA …)
    referenz/        Nachschlagen: Grundregeln und wo sie durchgesetzt sind, Befehle, externe Quellen, Checklisten
```

- **Eine Seite = ein Thema.** Braucht der Titel ein „und“, sind es vermutlich zwei Seiten (Ausnahmen, wo zwei Dinge
  untrennbar sind, sagt die Seite selbst).
- Dateinamen klein, mit Bindestrichen, ohne Datum und ohne Versionsnummer.
- Sprache: Deutsch. Code-Namen (Tabellen, Funktionen, Dateien) bleiben, wie sie im Code heißen.
- Ein neuer Ordner unter `pages/` erst, wenn er etwa zehn Seiten tragen würde; vorher fragen.

## Kopf jeder Seite

```yaml
---
title: <Titel>
type: system | funktion | referenz
status: stabil | entwurf | zu-pruefen
updated: JJJJ-MM-TT
code: [cockpit/datei.py, tests/test_datei.py]     # wo die Wahrheit steht
quellen: [notes/datei.md, https://…]              # externe Belege, falls die Seite welche nutzt
---
```

`status: zu-pruefen` heißt: Eine Aussage auf der Seite ist nicht am Code oder an einer Primärquelle belegt. Dazu gehört
immer ein Eintrag in `backlog.md`.

## Inhalt einer Funktionsseite

1. **Zweck** in zwei, drei Sätzen.
2. **Ablauf** aus Sicht des Eigentümers (was er sieht, was er bestätigt).
3. **Regeln im Code**: was automatisch geht, was gefragt wird, was nie passiert, mit Verweis auf Funktion und Datei.
4. **Daten**: Tabellen und Felder, die die Funktion schreibt.
5. **Grenzen und offene Punkte** (mit Link auf `backlog.md`).
6. **Tests**: welche Testdatei was absichert.
7. **Verwandte Seiten** als `[[seitenname]]`.

Was sich nicht ausfüllen lässt, steht ausdrücklich da („nicht gebaut“, „nicht geprüft“), statt wegzufallen.

## Verlinken

`[[seitenname]]` mit dem Dateinamen ohne Ordner und ohne Endung; Dateinamen sind über `pages/` hinweg eindeutig.
Im öffentlichen Repo sind sie in Markdown-Links umgewandelt, weil GitHub die Klammern nur als Text zeigt.
`[[backlog]]`, `[[index]]` und `[[log]]` zeigen auf die gleichnamigen Dateien in `docs/`. `tests/test_docs.py` prüft,
dass jeder Link auflöst und jede Seite im Index steht. Jede
Seite verlinkt mindestens eine andere und wird von mindestens einer verlinkt (oder steht im Index).

## Arbeitsabläufe

### Beim Bauen (jeder Meilenstein, jede größere Änderung)
1. Betroffene Seiten am geänderten Code nachziehen, `updated` setzen, neue Seiten anlegen.
2. `index.md` für jede berührte Seite aktualisieren.
3. Einen Eintrag in `log.md` anhängen.
4. Was offen bleibt, in `backlog.md`.

### Nachschlagen
Erst `index.md`, dann die Seiten; nur wenn die Doku es nicht hergibt, in den Code. Was dabei an Erkenntnis entsteht und
bleiben sollte, als Seite zurückschreiben.

### Prüfen („Doku prüfen“, etwa alle fünf Meilensteine)
Widersprüche zwischen Seiten und Code, Seiten ohne eingehenden Link, Seiten nicht im Index, Begriffe ohne eigene
Seite, `zu-pruefen` ohne Backlog-Eintrag. Ergebnis in `backlog.md` unter einer datierten Überschrift; Billiges sofort
beheben.

## log.md

Älteste Einträge oben, nur anhängen, nie umschreiben. Jeder Eintrag beginnt gleich, damit
`Select-String '^## \[' docs/log.md | Select-Object -Last 5` den Verlauf zeigt:

```
## [JJJJ-MM-TT] meilenstein | M8 Bank
## [JJJJ-MM-TT] entscheidung | <kurz>
## [JJJJ-MM-TT] doku | <was>
## [JJJJ-MM-TT] korrektur | <was im Log oder in der Doku falsch war>
```

Darunter eine kurze Liste: berührte Seiten, getroffene Entscheidungen mit Grund, Commit.

## backlog.md

Datierte Überschriften, ein Punkt pro Befund, jeder endet mit dem nächsten Schritt. Erledigtes wandert mit Datum und
einer Zeile zur Lösung nach „Erledigt“ unten, es wird nicht gelöscht.
