---
title: CSV-Import von Kontoauszügen
type: funktion
status: entwurf
updated: 2026-12-02
code: [cockpit/csvimport.py, cockpit/web_mieten.py, cockpit/templates/import_upload.html, cockpit/templates/import_mapping.html, cockpit/templates/import_vorschau.html, cockpit/samples/kontoauszug_demo.py, tests/test_mieten.py, tests/test_bank.py]
quellen: []
---

# CSV-Import von Kontoauszügen

## Zweck

Bringt Kontoumsätze aus dem CSV-Export des Online-Bankings in die Tabelle `umsatz`, damit die
[[mietkontrolle]] Zahlungen zuordnen kann. Das Cockpit setzt kein Bankformat voraus: Beim ersten Import eines Kontos
sagt der Eigentümer, welche Spalte was ist; dieses Profil gilt danach für das Konto, solange die Kopfzeile gleich
bleibt. Dieselbe Einfügefunktion nutzt auch der Bankabruf ([[bank-fints]]).

## Ablauf

1. **Hochladen** (`GET/POST /mieten/import`, `import_upload` in `cockpit/web_mieten.py`): Konto wählen (alle nicht
   archivierten Konten, unabhängig von `zugriff`), Datei wählen. Höchstens 5 MB, nicht leer.
2. **Spalten zuordnen** (`import_mapping.html`), nur wenn das Konto noch kein Profil hat oder die Kopfzeile der Datei
   nicht mehr zum gespeicherten Profil passt. Der Eigentümer sieht die ersten 25 Zeilen roh, die vorgeschlagene
   Kopfzeile ist markiert. Er wählt je Feld eine Spalte: Buchungstag, Betrag (mit Vorzeichen) *oder* Haben/Soll,
   Auftraggeber/Empfänger, IBAN Gegenseite, Verwendungszweck; dazu Datumsformat (TT.MM.JJJJ, TT.MM.JJ, JJJJ-MM-TT)
   und Dezimalzeichen. „Kopfzeile übernehmen“ zeigt die Auswahl für eine andere Zeile neu an.
   „Speichern und Vorschau“ speichert das Profil sofort (`import_spalten`).
3. **Vorschau** (`import_vorschau.html`): gelesene Buchungen (bis 200 angezeigt) und die nicht lesbaren Zeilen mit
   Zeilennummer und Grund (meist Summen- oder Kontostandszeilen am Ende). Noch ist nichts in `umsatz`.
4. **Importieren** (`import_bestaetigen`): erst dieser Knopf schreibt. Danach zeigt `/mieten` die Meldung
   „Import: n neu, m schon vorhanden, k Zeile(n) nicht lesbar.“

Beispiel aus der erfundenen Familie: Der Demo-Auszug des „Mietkonto Hafenkante“ (Vorspann, Kopfzeile in Zeile 3,
deutsches Zahlenformat, Windows-1252, Kontostandszeile am Ende) ergibt 11 Buchungen und 1 nicht lesbare Zeile; ein
zweiter Import derselben Datei ergibt 0 neu, 11 schon vorhanden. Der Demo-Ordner importiert diesen Auszug beim
Anlegen schon mit Profil (`cockpit/cli.py`), ordnet aber nichts zu.

## Regeln im Code

**Lesen der Datei** (`cockpit/csvimport.py`)
- `decode`: erst UTF-8 (mit oder ohne BOM), sonst Windows-1252, sonst Fehler „weder UTF-8 noch Windows-1252“.
- `sniff`: Trennzeichen aus den ersten 30 Zeilen; gewinnt `;`, `,` oder Tab mit der höchsten Anzahl in einer Zeile.
- `rows_of`: Python-`csv`-Modul, jede Zelle bleibt Text (getrimmt) und wird in den Vorlagen escaped angezeigt.
- `guess_header`: erste Zeile (unter den ersten 40) mit mindestens drei nicht leeren Zellen. Nur ein Vorschlag.
- `decimal_guess`: zählt in bis zu 30 Datenzeilen Muster wie `1.234,56` gegen `1234.56`; bei Gleichstand Komma.
  Vorbelegt, der Eigentümer bestätigt.

**Profil** (`Profil`, `profil_from_form`, `save_profil`)
- Pflicht: Buchungstag und entweder Betrag oder Haben-Spalte; Datumsformat und Dezimalzeichen müssen gewählt sein.
  Spaltennummern außerhalb der Kopfzeilenbreite werden abgelehnt (422 mit markierten Feldern).
- Gespeichert wird je Konto genau ein Profil (`csv_profil`, Upsert) mit der Kopfzeile als Text (`kopf`, Zellen
  klein geschrieben, mit `|` verbunden). Passt beim nächsten Upload die Zeile `kopfzeile` wörtlich dazu, geht es
  direkt zur Vorschau; sonst wird neu gefragt statt falsche Spalten zu lesen.
- Die Profiländerung steht im Protokoll (`audit.log` „csv_profil“).

**Werte** (`parse`, `parse_betrag`, `parse_datum`)
- Beträge: `€`, `EUR` und Leerzeichen werden entfernt; Minus vorne oder hinten (`47,11-`) gilt; danach muss
  `\d+(\.\d{1,2})?` passen, sonst Fehler. Ergebnis in ganzen Cent.
- Haben/Soll statt Betrag: ist Haben gefüllt, zählt Haben; sonst Soll, immer negativ.
- Datum: das gewählte Format streng (TT.MM.JJ nur zweistellig, Jahr + 2000); ungültige Tage wie 31.02. sind Fehler.
- Leere Zeilen werden übersprungen; jede andere nicht lesbare Zeile kommt mit Nummer und Grund in die Fehlerliste,
  nichts wird geraten. Texte werden gekürzt: Gegenseite 200, IBAN 40, Zweck 500 Zeichen.

**Wartende Dateien** (`ablegen`, `lesen`, `loeschen`, `aufraeumen`)
- Bis zur Bestätigung liegt die Datei als `import-<token>.csv` im `tmp/` des Datenordners, der Originalname daneben
  als `import-<token>.name` (höchstens 120 Zeichen). Das Token ist zufällig (`secrets.token_urlsafe(24)`); ein
  Token, das nicht `[A-Za-z0-9_-]{20,64}` entspricht, wird abgelehnt.
- Nach dem Import werden beide Dateien gelöscht; bei jedem neuen Upload räumt `aufraeumen` alles in `tmp/` weg,
  was älter als einen Tag ist. Ist die Datei weg, heißt es „bitte neu hochladen“ (422).
- Beim Bestätigen werden Zeichensatz und Trennzeichen aus der Datei neu erkannt; aus dem Profil gelten nur Kopfzeile,
  Spalten, Datumsformat und Dezimalzeichen.

**Doppelte** (`einfuegen`, auch von `cockpit/bank.py` benutzt)
- `einfuegen` ist der einzige Weg in `umsatz`, für CSV-Dateien und Bankabrufe.
- Regel: Für jede Kombination aus Konto, Buchungstag und Betrag wird gezählt, wie viele Zeilen das Konto schon hat.
  Die ersten so vielen Zeilen dieser Kombination in der neuen Lieferung gelten als „schon vorhanden“, jede weitere
  wird eingefügt. Gegenseite und Zweck werden bewusst nicht verglichen, weil CSV und FinTS sie verschieden schreiben.
- Folge: Ein überlappender Import fügt nichts doppelt ein, und zwei echt gleiche Zahlungen an einem Tag in einer
  Datei bleiben beide erhalten.
- Jede Zeile bekommt `hash` = SHA-256 aus Konto, Buchungstag, Betrag und laufender Nummer innerhalb der Kombination
  (Spalte ist `UNIQUE`). Der Hash ist eine Absicherung, nicht die Duplikatregel.
- Jeder Lauf legt eine Zeile in `umsatz_import` an und schreibt ins Protokoll „n neu, m schon vorhanden,
  k nicht lesbar“. Alles in einer Transaktion.

**Was nie passiert**: Kein Import ohne Klick auf „Importieren“; keine Zuordnung zu Verträgen (das macht die
[[mietkontrolle]] als Vorschlag); keine Löschung von Umsätzen.

## Daten

- `csv_profil`: `konto_id` (Schlüssel), `kopf`, `trennzeichen`, `kodierung`, `kopfzeile`, `spalten_json`,
  `datumsformat`, `dezimal`, `updated_at`.
- `umsatz_import`: `konto_id`, `dateiname`, `sha256` der Datei, `zeilen`, `neu`, `doppelt`, `created_at`.
- `umsatz`: `konto_id`, `buchungstag`, `betrag_cent`, `gegenseite`, `gegen_iban` (ohne Leerzeichen), `zweck`, `hash`,
  `import_id`, `created_at`; `ignoriert_grund` setzt erst die [[mietkontrolle]].
- `protokoll`: Einträge „csv_profil“ und „umsatz_import“.
- Dateien in `tmp/` des Datenordners, höchstens einen Tag.

## Grenzen und offene Punkte

- Der Docstring oben in `cockpit/csvimport.py` sagt, der Hash enthalte auch Gegenseite, IBAN und Zweck. Der Code
  (`_hash`) nimmt nur Konto, Tag, Betrag und laufende Nummer, und doppelt wird über Anzahl gezählt, nicht über den
  Hash. Diese Seite folgt dem Code; der Docstring ist veraltet (siehe [[backlog]]).
- Die Duplikatregel setzt voraus, dass CSV und Bankabruf denselben Buchungstag liefern. Ordnet der Eigentümer im
  Profil die Wertstellung statt des Buchungstags zu, kann derselbe Umsatz zweimal ankommen. Nicht abgesichert.
- Ein Export, der einen Tag nur teilweise enthält, und ein späterer mit dem ganzen Tag sind richtig behandelt; zwei
  verschiedene Zahlungen mit gleichem Betrag am gleichen Tag sind für die Regel aber nicht unterscheidbar.
- Der Kommentar an `Profil.spalten` erlaubt für `zweck` eine Liste von Spalten; Formular und `parse` können das
  nicht. Mehrspaltige Verwendungszwecke sind nicht gebaut.
- Zeichensätze außer UTF-8 und Windows-1252 (etwa ISO-8859-15 mit Euro-Zeichen an anderer Stelle) sind nicht
  vorgesehen; Windows-1252 dekodiert fast jede Bytefolge, eine falsche Erkennung fiele erst in der Vorschau auf.
- Der Import ist für jedes Konto möglich, auch für eines mit Abruf per FinTS oder „manuell“.

## Tests

- `tests/test_mieten.py`: Demo-Auszug lesen (Zeichensatz, Trennzeichen, Kopfzeile, Dezimalzeichen, 11 Zeilen und
  1 Fehlerzeile), Beträge und schlechte Beträge, Datumsformate und ungültiges Datum, zweimal importieren fügt nichts
  hinzu, zwei gleiche Zeilen in einer Datei bleiben beide, Pflichtfelder im Zuordnungsformular, der ganze Ablauf über
  die Seiten (Zuordnen, 422 ohne Datum, Vorschau, Import, zweiter Upload geht direkt zur Vorschau, unbekanntes Token
  422), Grenzen beim Upload (über 5 MB, leer, kein Konto).
- `tests/test_bank.py`: `test_csv_and_bank_of_the_same_days_do_not_double` (CSV und Bankabruf über `einfuegen`).
- Alle genannten Tests liefen am 2026-12-02 grün.

## Verwandte Seiten

- [[mietkontrolle]]: was mit den Umsätzen danach geschieht.
- [[bank-fints]]: der zweite Weg in `umsatz`, mit derselben Duplikatregel.
- [[stammdaten]]: Konten, ihr `zugriff` und ihre IBAN.
- [[backlog]]
