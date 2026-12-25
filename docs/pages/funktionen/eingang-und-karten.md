---
title: Eingang und Karten
type: funktion
status: stabil
updated: 2026-12-25
code: [cockpit/eingang.py, cockpit/vorschlag.py, cockpit/karten.py, cockpit/web_eingang.py, cockpit/templates/eingang.html, cockpit/templates/karte.html, tests/test_eingang.py, tests/test_mail.py]
quellen: []
---

# Eingang und Karten

Zwei Themen auf einer Seite, weil sie untrennbar sind: Der Eingang macht aus einem Dokument einen geprüften
Vorschlag, die Karte ist der Ort, an dem der Eigentümer ihn annimmt oder verwirft.

## Zweck

Fotos, Scans, PDFs, getippte Notizen und Mails (siehe [mail-eingang](mail-eingang.md)) werden aufgenommen, gelesen und als Karte
vorgeschlagen: Beleg, Aufgabe, Termin, Ablage oder Prüfung. Nichts wird angelegt oder gebucht, bevor der Eigentümer
eine Karte annimmt.

## Ablauf

1. Seite `/eingang`: mehrere Dateien und/oder eine Notiz hochladen (`POST /eingang/hochladen`; übernommen werden die ersten 50
   Dateien je Formular, weitere nennt eine Meldung). Ist eine Datei fehlerhaft, leer oder abgeschnitten, nennt die Seite
   sie; die übrigen werden trotzdem verarbeitet. Neue Dokumente werden im Hintergrund verarbeitet; der Job `eingang` (alle 6 Stunden, [ablaeufe-und-n8n](../system/ablaeufe-und-n8n.md))
   und der Knopf „jetzt verarbeiten“ greifen alles mit Status `neu` auf.
2. Ohne KI-Freigabe zeigt die Seite einen Hinweis; jedes Dokument wird dann eine Prüfkarte „KI ist aus“
   ([ki-stufen-und-kosten](ki-stufen-und-kosten.md)).
3. Karte `/eingang/{id}`: Vorschlag mit Stufe und Modell, Begründung, Prüfungsprobleme, „Im Dokument gefunden“ mit den
   zitierten Stellen, unsicher gelesene Stellen, das Dokument selbst. Das Formular ist vorbefüllt und änderbar.
4. „Annehmen“ legt genau ein Ding an; „Verwerfen“ braucht einen Grund. Beides geht je Karte nur einmal; wird ein
   angenommener Beleg storniert ([buecher](buecher.md)), ist seine Karte wieder offen.
5. Bei Mail-Karten: „Antwort entwerfen“ erzeugt Text zum Kopieren.

## Regeln im Code

**Aufnahme** (`eingang.aufnehmen`, `eingang.notiz`)
- Format nur an den ersten Bytes (`erkennen`): PDF, JPEG, PNG, HEIC; sonst Fehler. Höchstens 20 MB, leere Dateien
  werden abgelehnt. Der Dateiname zählt nicht.
- Fotos (`foto_normalisieren`): aufgerichtet nach EXIF, höchstens 2000 px, Graustufen-PNG, als neues Bild ohne EXIF,
  XMP oder ICC gespeichert. Das Original wird nicht behalten.
- PDF: Textschicht mit pypdf (`pdf_text`). Ohne Text gilt es als `scan`.
- Gespeichert unter `dokumente/<Jahr>/<sha256>.<ext>` im Datenordner. Dieselbe Datei zweimal ist ein Dokument.
- Notiz: höchstens 5000 Zeichen; gleiche Notiz am gleichen Tag ist ein Dokument.

**Schwärzen und Injection** (`schwaerzen`, `spricht_ki_an`, Muster aus mail-to-ledger übernommen)
- Werte nach Passwort, Kennwort, TAN, OTP, PIN-Code, Sicherheitscode u. a. werden zu `[geschwärzt]`, bevor der Text
  gespeichert wird; gespeichert wird nur der geschwärzte Text (`dokument.geschwaerzt` merkt den Fund).
- Spricht ein Text ein KI-System an (deutsche und englische Muster in `INJECTION`), wird er an kein Modell geschickt:
  Prüfkarte durch `regel`, `injection: true`, Hinweis auf der Karte. Auch kein Antwortentwurf.
  Bei Fotos und Scans greift die Regel erst nach der Abschrift: Das Bild selbst war dann schon beim
  Transkriptionsmodell. Die Karte sagt das.

**Abschrift** (`transkribieren`): Fotos und Scans ohne Text gehen als Bild bzw. PDF an die Transkriptionsstufe.
Unsichere Stellen kommen als `⟦?…⟧` zurück und landen in `zweifel_json`; die Karte warnt, dass die Werte aus einer
Abschrift stammen.

**Stufen** (`vorschlag.vorschlagen`): Regeln → Haiku → Sonnet → Opus → Prüfliste.
- Regeln: Injection; weniger als zwei Wörter mit drei Buchstaben („kein lesbarer Text“); KI aus.
- Eine Stufe zählt nur, wenn `pruefen` nichts findet. Wählt das Modell `pruefung` oder meldet `sicher: false`, geht es
  eine Stufe höher. Ablehnung oder Fehler einer Stufe ebenso. Findet keine Stufe einen geprüften Vorschlag, wird es
  eine Prüfkarte mit den Werten der letzten Stufe als Vorbelegung.

**Das Modell zitiert, der Code liest** (`pruefen`)
- Das Modell liefert keine Werte, sondern Ausschnitte (`datum_text`, `brutto_text`, `ust[].betrag_text`,
  `faellig_text`, `uhrzeit_text`). Der Code sucht den Ausschnitt im Text (`im_text`, nach Normalisierung von
  Groß/klein und Leerraum) und liest den Wert selbst (`datum_aus`, `betrag_cent`, `uhrzeit_aus`).
- Nicht gefunden oder nicht lesbar ist ein Problem. Ein Betrag in einer Zeile mit `⟦?` ist kein Betrag.
- USt nur aus einer Zeile mit USt-/MwSt-Wort, ohne Versicherungsteuer u. Ä., und mit dem Satz „19 %“ bzw. „7 %“.
- „bis Freitag“ oder „binnen zwei Wochen“ ergibt kein Datum. „17.12.“ ohne Jahr wird der nächste solche Tag ab dem
  Erfassungsdatum.
- Absender, der nicht im Text steht, wird verworfen. Beleg braucht einen Gesamtbetrag, Steuer kleiner als dieser;
  Termin braucht einen Tag; Aufgabe und Termin brauchen einen Titel.

**Objekt findet der Code** (`objekt_finden`): Straße mit Hausnummer, Objektname oder ein Einheitenname (mind. 5
Zeichen), der nur zu einem Objekt gehört. Nennt das Dokument zwei Objekte: keins. Der bloße Straßenname zählt nur,
wenn das Modell dasselbe Objekt vorschlug. Beispiel: „Leistungsort: Hafenkante 3“ ergibt `HK`.

**Annehmen** (`karten.annehmen`) mit den Werten aus dem Formular:
- `beleg`: Zeile in `beleg` (Gesamtbetrag nötig, Gutschrift mit Minus, bis zu drei USt-Zeilen mit 7 oder 19 %,
  Rechtsträger, Objekt, Kategorie); weiter in [buecher](buecher.md).
- `aufgabe` / `termin`: über `stammdaten.create`, mit `dokument_id`; ein Termin braucht einen Tag.
- `ablage`: setzt Ablageart, Absender, Objekt und Notiz am Dokument.
- Die Karte behält den Vorschlag; das Protokoll (`eingang_annehmen`) zeigt Vorschlag und Ergebnis.

**Antwortentwürfe** (`vorschlag.antwort_entwerfen`): nur für Karten aus Mails, nur mit KI-Freigabe (sonst 409), mit
der mittleren Stufe und 0,10 USD Budget je Klick. Der Text wird gespeichert und angezeigt; das Cockpit kann keine Mail
senden.

## Daten

`dokument` (Datei, Text, `text_quelle`, `zweifel_json`, `geschwaerzt`, Status `neu → vorschlag → erledigt|verworfen`,
`fehler`), `eingang` (Art, `vorschlag_json`, `entschieden_durch`, `pruefungen_json`, `grund`, Ergebnis, `entwurf`),
`beleg`, `aufgabe.dokument_id`, `termin.dokument_id`, `ki_lauf`, `ki_cache`. Protokoll: `dokument_neu`,
`eingang_karte`, `eingang_annehmen`, `eingang_verwerfen`, `antwortentwurf`.

## Grenzen und offene Punkte

- Fotos und Scans gehen als Bild an das Transkriptionsmodell, bevor geschwärzt und auf Injection geprüft werden kann;
  beides greift erst am abgeschriebenen Text. Die Meldung von `ki-freigabe --erteilen` sagt das.
- Die Normalisierung entfernt „(erfunden)“, eine Eigenheit der Beispieldaten im Produktivcode.
- Die Startseite zählt offene Karten nicht mit; sie stehen auf der Prüfliste.

Siehe [backlog.md](../../backlog.md).

## Tests

- `tests/test_eingang.py`: Stufen und Eskalation, geratene Beträge, Versicherungsteuer, gerechnete Daten, unsichere
  Lesung, Injection ohne Modellaufruf, Objektsuche, Kosten und Cache, Budget, API-Fehler, keine Freigabe, Foto ohne
  Metadaten, unbekannte Dateien, Upload mit fehlerhaften oder zu vielen Dateien, Schwärzen, PDF-Textschicht, Annehmen und Verwerfen, Gutschrift, Seiten und Login.
- `tests/test_mail.py`: Injection-Mail ohne Entwurf, Entwurf nur als Text.
- `tests/test_eval_inbox.py`: der ganze Weg mit dem Orakel ([goldset-und-messung](goldset-und-messung.md)).

## Verwandte Seiten

[ki-stufen-und-kosten](ki-stufen-und-kosten.md) · [mail-eingang](mail-eingang.md) · [goldset-und-messung](goldset-und-messung.md) · [buecher](buecher.md) · [grundregeln](../referenz/grundregeln.md)
