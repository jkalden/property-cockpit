---
title: Verträge und lease-desk
type: funktion
status: entwurf
updated: 2026-12-23
code: [cockpit/vertraege.py, cockpit/leasedesk.py, cockpit/web_vertraege.py, cockpit/samples/leasedesk_demo.py, cockpit/templates/ld_import.html, tests/test_vertraege.py, tests/test_guards.py]
quellen: [lease-desk lease_desk/store.py (SCHEMA), lease-desk lease_desk/contracts.py (terms_of, answers_of)]
---

# Verträge und lease-desk

Zwei Themen auf einer Seite, weil sie untrennbar sind: Die Übernahme aus lease-desk erzeugt genau die Verträge und
Bedingungen, die die Vertragsseiten zeigen.

## Zweck

Ein Vertrag hält fest, wer welche Einheiten von wem mietet, ab wann und zu welcher Miete. Miete und Nebenkosten
ändern sich nur über neue, datierte Bedingungszeilen. Werte aus lease-desk (das Programm, das die Vertrags-PDFs mit
wörtlichem Zitat ausliest) kommen als Vorschlag mit Zitat, Seite und Prüfsumme der Datei; angelegt wird erst, wenn der
Eigentümer das ganze Formular bestätigt.

## Ablauf

- `/vertraege` listet die nicht archivierten Verträge mit Einheiten, Mieter, Vermieter und heute geltender Miete.
  Ist `COCKPIT_LEASEDESK_DB` nicht gesetzt, steht dort ein Hinweis.
- **Von Hand**: `/vertraege/neu` mit Kürzel (z. B. HK-RAD), Mieter aus der Liste oder als neuer Name, Vermieter
  (z. B. GBR-HK), Mietkonto, Beginn, Ende der festen Laufzeit, Art, Status, Einheiten (z. B. HK-1) und der ersten
  Bedingung (Nettomiete, Nebenkosten, USt, Fälligkeitstag, Anpassung).
- **Vertragsseite** `/vertraege/<id>`: „Miete heute“, die Bedingungen im Zeitverlauf (stornierte grau mit Grund),
  ein Formular „Neue Bedingungen ab einem Datum“, die Herkunft der Werte aus lease-desk, Einheiten, Angaben,
  Archivieren.
- **Aus lease-desk**: `/vertraege/lease-desk` listet die Dokumente; Nachträge hängen unter ihrem Vertrag, schon
  übernommene sind markiert. `/vertraege/lease-desk/<doc_id>` zeigt jede Angabe mit Status, Seite und Zitat und ein
  vorausgefülltes Formular. Vorausgefüllt ist nur, was lease-desk akzeptiert hat; Unsicheres steht daneben mit Grund
  („lease-desk unsicher … bitte selbst prüfen und eintragen“). Spätere Mietstufen (Staffel, Nachträge) sind
  Häkchen; unsichere sind gesperrt. Andere Änderungen aus Nachträgen (z. B. neues Laufzeitende) stehen nur zum Lesen
  da. Erst „Übernehmen“ legt den Vertrag an; ein schon übernommenes Dokument leitet auf seinen Vertrag weiter.
- Ist die lease-desk-Datenbank nicht da oder hat sie ein anderes Schema, antwortet die Liste mit 503 und dem Grund.

## Regeln im Code

- **Vertrag** (`vertraege.create()`, `update()`, `_clean_vertrag()`): Kürzel Pflicht und eindeutig; Mieter, Vermieter,
  Konto müssen existieren; Ende nicht vor Beginn; `art` ist `schriftlich`, `ohne_vertrag` oder `unklar`. Ein neu
  getippter Mieter wird in derselben Transaktion als Partei (`mieter`) angelegt; scheitert der Vertrag, bleibt keine
  halbe Partei zurück. `update()` ändert nur die übergebenen Felder: Ein fehlendes behält seinen Wert, ein leer
  geschicktes wird geleert. Einheiten ändern geht über `set_einheiten()` (Protokoll mit alt/neu).
- **Bedingungen mit Datum** (`add_bedingung()`, `_insert_bedingung()`, `bedingung_am()`): Es gilt die jüngste nicht
  stornierte Zeile mit `gueltig_ab` am oder vor dem Tag. Eine zweite Zeile mit demselben Datum wird abgelehnt („die
  alten erst stornieren“). Eine neue Bedingung von Hand braucht ein Datum; nur die erste beim Anlegen übernimmt den
  Vertragsbeginn und darf ohne Datum sein. Beträge (`cent()`): Euro mit höchstens zwei Nachkommastellen, nicht
  negativ, gespeichert als Cent. Fälligkeitstag 1 bis 31.
- **Storno statt Ändern** (`storno_bedingung()`): nur mit Grund; die Zeile bleibt mit `storniert_am` und
  `storno_grund` stehen.
- **lease-desk nur lesend** (`leasedesk.connect()`): Öffnen mit SQLite `mode=ro`, jede Schreibung scheitert in
  SQLite; das Modul enthält kein INSERT/UPDATE/DELETE/DDL und kein `commit` (geprüft in `tests/test_guards.py`).
  Bei jedem Öffnen prüft `check_schema()` die benötigten Spalten von `documents` und `terms` (und `answers`, falls
  vorhanden) und verweigert mit der Liste der fehlenden.
- **Antworten des Eigentümers in lease-desk** (`terms_of()`): wie in lease-desks eigenem `terms_of` – `confirmed` und
  `corrected` machen den Wert akzeptiert, `absent` macht ihn „nicht gefunden“, `wrong` setzt ihn auf `review`. Eine
  Antwort gilt nur für die Dateiversion (SHA-256), für die sie gegeben wurde.
- **Nur akzeptierte Werte sind Vorschläge** (`Term.usable`, `vorschlaege()`): Status `accepted`, gefunden, nicht
  leer, und die Umwandlung gelingt (`euro_to_cent()`, `iso_date()`, USt `ja`/`nein`, Anpassung `keine`/`staffel`/
  `index`). Fotos und OCR-Quellen kommen in der Demo als `review` und füllen nichts vor.
- **Zitat nur, wo es den Wert trägt** (`import_lease()`): Ein Feld (Beginn, Ende, Nettomiete, Nebenkosten, USt,
  Anpassung) bekommt einen Beleg in `vertrag_beleg` nur, wenn der bestätigte Wert gleich dem akzeptierten
  lease-desk-Wert ist. Hat der Eigentümer den Wert in lease-desk korrigiert, wird kein Zitat und keine Seite
  gespeichert, sondern `ld_status = owner_corrected` (das Zitat zeigt sonst den ursprünglich gelesenen Wert).
  Selbst getippte abweichende Werte gelten als Eingabe des Eigentümers, ohne Beleg.
- **Mietstufen** (`leasedesk.stufen()`): aus `staffel_steps` des Vertrags und aus `changes` der Nachträge
  (Nettomiete, Nebenkosten), je mit eigenem Zitat und der Prüfsumme des Quelldokuments. Eine unsichere Stufe wird
  auch per manipuliertem Formular abgelehnt. Hebt ein akzeptierter Nachtrag die Staffel auf (`staffel_steps` → leere
  Liste), fallen die Staffelstufen nach seinem Datum weg, wie in lease-desks `contract_state`; eine Stufe am selben Tag
  weicht nur, wenn der Nachtrag selbst eine Nettomiete nennt. Ist lease-desk beim Nachtrag unsicher, bleiben die
  Stufen stehen und die Aufhebung steht unter „Weitere Änderungen“.
- Ein Dokument wird nur einmal übernommen (`bereits_uebernommen()`, solange der Vertrag nicht archiviert ist).
- **Hinweise** (`vertraege.hinweise()`): ohne schriftlichen Vertrag, keine Einheit, kein Mieter, laufender Vertrag
  ohne Nettomiete oder mit unklarer USt, unbestätigte Vertragsdaten (info), Einheit ohne laufenden Vertrag (info),
  und – wenn lease-desk erreichbar ist (`ld_shas()`) – Dokument fehlt in lease-desk oder Datei hat sich seit der
  Übernahme geändert (Vergleich der SHA-256).

## Daten

`vertrag` (mit `art`, `status`, `konto_id`, `ld_doc_id`, `ld_sha256`, `archiviert_am`), `vertrag_einheit`,
`vertragsbedingung` (`gueltig_ab`, `nettomiete_cent`, `nebenkosten_cent`, `ust`, `faellig_tag`, `anpassung`,
`quelle`, `status`, `storniert_am`, `storno_grund`), `vertrag_beleg` (`feld`, `wert`, `zitat`, `seiten`,
`ld_doc_id`, `ld_sha256`, `ld_status`); neue Mieter in `partei`; alles mit Eintrag in `protokoll`. In lease-desk wird
nichts geschrieben.

## Grenzen und offene Punkte

Siehe [backlog](../../backlog.md).

- Indexmiete (lease-desk `index_clause`), Kündigungsfristen, Optionen und Kaution werden nicht übernommen.
- Die Storno-Route `/vertraege/<id>/bedingung/<bid>/storno` prüft nicht, ob die Bedingung zu diesem Vertrag gehört.
- Ohne erreichbare lease-desk-Datenbank fehlen die Hinweise zu geänderten Dateien still.
- Ein Archivieren lässt sich nicht rückgängig machen; danach kann dasselbe Dokument erneut übernommen werden.

## Tests

- `tests/test_vertraege.py`: Leser nur lesend, Schemaänderung abgelehnt, fehlende Konfiguration, Nachträge unter dem
  Vertrag und Antworten nur für die aktuelle Dateiversion, nur akzeptierte Werte nutzbar, Stufen aus Staffel und
  Nachtrag, Betragsumwandlung, Bedingungen nach Datum, gleicher Tag nur nach Storno mit Grund, Betragsprüfung,
  mündliches Mietverhältnis und Hinweise, keine halbe Partei, Ende vor Beginn, geänderte Datei, Zitate nur für
  unveränderte Werte (`owner_corrected`), unsichere Stufe abgelehnt, aufgehobene Staffel, partielles Ändern, Seiten (Vorausfüllung, HTML-Escaping, ganze
  Übernahme, Vertragsseiten, 503 ohne lease-desk).
- `tests/test_guards.py`: `cockpit/leasedesk.py` enthält keine schreibenden SQL-Wörter.

## Verwandte Seiten

[stammdaten](stammdaten.md) · [mietkontrolle](mietkontrolle.md) · [fristen-und-kalender](fristen-und-kalender.md) · [csv-import](csv-import.md) · [bank-fints](bank-fints.md)
