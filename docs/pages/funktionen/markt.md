---
title: Markt
type: funktion
status: entwurf
updated: 2026-12-03
code: [cockpit/markt.py, cockpit/web_markt.py, cockpit/config/markt.yaml, cockpit/templates/markt.html, cockpit/templates/_chart.html, deploy/n8n/workflows_bauen.py, tests/test_markt.py, tests/test_n8n_workflows.py]
quellen: [notes/marktdaten.md]
---

# Markt

## Zweck

Marktwerte aus erlaubten Quellen neben die eigenen Zahlen stellen: eigene Nettomiete je m² gegen eine Marktspanne,
Verläufe von Indizes und Zinsen. Jeder Wert trägt Quelle, Stichtag, Fundstelle und Lizenzvermerk (Grundregel 8).

## Ablauf

- `/markt`: oben die Vergleiche „eigene Miete gegen Marktspanne“ je Objekt, darunter je Reihe ein kleines
  Liniendiagramm, dann das Formular, alle Marktwerte (mit Storno), die Quellen mit Lizenz, die ausgeschlossenen
  Portale und die letzten Lieferungen des Prüflaufs.
- Von Hand: Quelle aus dem Katalog wählen, beschreiben, was genau der Wert ist, Stichtag, Wert oder Spanne, Einheit,
  Fundstelle; optional ein Objekt (dann erscheint der Vergleich).
- Automatisch: der Prüflauf in n8n holt alle 14 Tage die Katalogreihen und liefert die Rohantwort an die App
  ([ablaeufe-und-n8n](../system/ablaeufe-und-n8n.md)).

## Regeln im Code

- **Katalog** (`config/markt.yaml`): Quellen mit Lizenz, Namensnennung und `automatisch`; Reihen mit Quelle, Einheit,
  Format, Fundstelle; `verboten` mit Merkmalen (Namen, Domains) und Grund. Eine neue Quelle erst nach Prüfung der
  Bedingungen und deinem OK.
- **Von Hand** (`markt.erfassen`): nur Katalogquellen; Text mit einem verbotenen Merkmal (ImmobilienScout24,
  Kleinanzeigen, Immowelt/Immonet) wird in Titel und Fundstelle abgewiesen; Quelle „Beispielquelle (erfunden)“ nur in
  Demo-Ordnern; Wert oder vollständige Spanne Pflicht; derselbe Punkt (Quelle, Reihe, Stichtag, Objekt) nur einmal
  aktiv; Korrektur über Storno mit Grund. Der Lizenzvermerk wird aus dem Katalog gebildet.
- **Lieferung** (`POST /api/hooks/markt/<reihe>`, `markt.einspielen`): signiert über
  `<ts>.markt.<reihe>.<SHA-256 des Rohinhalts>` (`jobs.markt_nachricht`, `jobs.check_signed`: Zeit, Signatur,
  Wiederholung); nur Katalogreihen einer automatischen Quelle; höchstens 2 MB. Jede Lieferung steht in
  `markt_abruf`. Gleicher SHA-256 wie die letzte fehlerfreie Lieferung: nichts geschrieben. Sonst geparst: neuer
  Stichtag → neuer Punkt; anderer Wert → alter Punkt storniert („von der Quelle revidiert“), neuer Punkt; gleicher
  Wert → nichts.
- **Parser** (`PARSER`): `bbk_sdmx_csv` prüft Spalten, Reihenschlüssel, Dezimalpunkt und Zeitangabe und verweigert
  alles andere; fehlende Werte werden übersprungen, nicht gefüllt. Reihen im Format `roh` (GENESIS) haben noch keinen
  Parser: die Antwort wird als Datei in `markt-roh/` im Datenordner gespeichert, kein Wert geschrieben, ein Hinweis
  gezeigt.
- **Hinweise** (`markt.hinweise`, in [fristen-und-kalender](fristen-und-kalender.md) über `ablauf_hinweise`): letzte Lieferung älter als
  21 Tage (erst nachdem es einmal eine gab); letzte Lieferung einer Reihe mit Fehler.
- **Diagramme** (`linie`, `spanne_geo`, `_chart.html`): eine Reihe je Diagramm (verschiedene Basisjahre nie auf eine
  Achse), Linie 2 px, Endpunkt, Tooltip je Punkt über `<title>`, Tabellenansicht; Spanne als Band auf einer Skala ab
  0 mit Markierung der eigenen Miete; Beschriftung in Textfarben. Eigene Miete je m² aus [ueberblick-und-frage](ueberblick-und-frage.md); ist
  sie nicht berechenbar, steht der Grund da.

## Daten

`marktpunkt`, `markt_abruf` (Migration 14, [datenbank](../system/datenbank.md)); Dateien in `markt-roh/` im Datenordner.

## Grenzen und offene Punkte

- GENESIS (Verbraucherpreisindex, Häuserpreisindex) liefert noch keine Werte, bis ein Parser an einer echten Antwort
  gebaut ist; dafür braucht n8n deinen Token.
- Bundesweite Nettokaltmieten-Reihe nicht verifiziert; Hamburger Mietenspiegel und Bodenrichtwerte nur von Hand.
- Keine Indexmieten-Rechnung aus dem Verbraucherpreisindex. Siehe [backlog](../../backlog.md).

## Tests

`tests/test_markt.py`: nur Katalogquellen, Portale abgewiesen, Beispielquelle nur in der Demo, Storno; Katalog mit
Lizenz, ungeklärte Lizenz nie automatisch; Prüflauf schreibt nur Neues oder Revidiertes; Bundesbank-Parser streng;
Rohablage ohne Werte; Lieferung über den Inhalt signiert; Tagesübersicht ohne Beträge und Namen; Diagramme; Seiten.
`tests/test_n8n_workflows.py`: Workflows aktuell, ohne Geheimnis und `$env`, passend zu Routen, Abläufen und Katalog.

## Verwandte Seiten

[ablaeufe-und-n8n](../system/ablaeufe-und-n8n.md) · [ueberblick-und-frage](ueberblick-und-frage.md) · [grundregeln](../referenz/grundregeln.md) · [externe-quellen](../referenz/externe-quellen.md)
