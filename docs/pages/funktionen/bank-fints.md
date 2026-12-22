---
title: Bankabruf per FinTS
type: funktion
status: zu-pruefen
updated: 2026-12-02
code: [cockpit/bank.py, cockpit/bank_fints.py, cockpit/web_bank.py, cockpit/templates/bank.html, cockpit/templates/bank_tan.html, cockpit/samples/bank_demo.py, cockpit/jobs.py, cockpit/secretstore.py, cockpit/cli.py, tests/test_bank.py, tests/test_guards.py]
quellen: [notes/fints-registrierung.md]
---

# Bankabruf per FinTS

## Zweck

Holt Kontostände und Umsätze direkt bei der Bank (FinTS/HBCI mit PIN/TAN), statt auf einen CSV-Export zu warten.
Nur Lesen: Das Cockpit kann keine Zahlung auslösen. Die Umsätze landen über dieselbe Funktion wie der
[[csv-import]] in `umsatz` und stehen dann in der [[mietkontrolle]].

## Ablauf

1. **Einrichten am Rechner**: `python -m cockpit bank-einrichten <name> --blz … --server https://… --benutzer …
   [--tan-verfahren …] [--tan-medium …]` (`cmd_bank_einrichten`, `cockpit/cli.py`). Die PIN wird zweimal verdeckt
   abgefragt und nur im Tresor des Betriebssystems abgelegt. Dazu braucht es die FinTS-Produkt-ID im Tresor
   (`set-secret fints_produkt_id`); wie man sie beantragt, steht in `notes/fints-registrierung.md`
   (nicht im öffentlichen Repo).
2. **Konten freischalten** in den [[stammdaten]]: IBAN eintragen und Abruf „FinTS“. Nur solche Konten werden
   abgerufen. Im Beispiel der erfundenen Familie ist das das „Geschäftskonto NUF“.
3. **Erster Abruf** auf der Seite „Bank“ („Jetzt abrufen“) oder mit `python -m cockpit bank-abruf <name>`. Will die
   Bank eine Freigabe, erscheint die Seite „Freigabe für …“:
   - App-Verfahren (decoupled, etwa BestSign oder pushTAN): in der Banking-App freigeben, dann „In der App
     freigegeben“ drücken. Kein Eingabefeld.
   - TAN zum Eintippen: Feld „TAN“, „Senden“.
   - Bild-Verfahren (photoTAN/QR): Hinweis, dass das Cockpit das nicht kann; ein App-Verfahren wählen.
   - „Abbrechen“ beendet den Dialog mit der Bank.
4. **Ergebnis**: „Abruf fertig: n neu, m schon vorhanden, k nicht lesbar.“, dazu die Zahl nicht abgerufener Konten
   desselben Zugangs. Je Zugang: letzter Abruf, Resttage der Freigabe, wartende Freigabe, letzter Fehler, je Konto
   Saldo und Stand (IBAN gekürzt). Danach läuft der Ablauf „bank“ alle 12 Stunden über n8n.

## Regeln im Code

**Nur lesen**: `fints` wird nur in `cockpit/bank_fints.py` importiert, erst beim Abruf. Der Client steckt in der Tür
`NurLesenBank` (Konten, Saldo, Umsätze, TAN-Verfahren und -Medium wählen, `send_tan`, `deconstruct`); `send_tan`
nimmt eine TAN nur für eine Anfrage, die eine eigene Leseanfrage ausgelöst hat. `tests/test_guards.py` prüft: kein
`fints`-Import anderswo, keine Zahlungsnamen im Quelltext, in `bank_fints.py` nur erlaubte Aufrufe am Client.

**Nur bekannte Konten**: `bank.starten` übergibt die IBANs aller nicht archivierten Konten mit `zugriff='fints'`;
nur für diese lädt `bank_fints.ablauf` Saldo und Umsätze, andere Konten desselben Zugangs (etwa private) werden nur
gemeldet. `bank.einspielen` speichert ebenso nur bekannte Konten. `bank.hinweise` meldet FinTS-Konten ohne IBAN.

**Zeitraum** (`bank.zeitraum`): erst 89 Tage zurück, danach ab 10 Tage vor dem Ende des letzten Abrufs, nie weiter
als 89 Tage zurück.

**TAN-Ablauf im Speicher** (`bank.starten`, `weiter`, `_treiben`, `_VORGAENGE`)
- Ein Abruf ist ein Generator, der bei jeder TAN-Anfrage anhält. Der angehaltene Vorgang liegt nur im Arbeitsspeicher
  des Prozesses unter einer zufälligen Kennung, höchstens 600 Sekunden (`VORGANG_SEKUNDEN`); `_aufraeumen` schließt
  ältere Vorgänge und beendet damit den Bankdialog. Nichts davon wird auf die Platte geschrieben.
- Bei „decoupled“ schickt die Seite keine TAN (`None`); sonst muss die TAN `[A-Za-z0-9]{4,12}` sein. Ein Tippfehler
  lässt den Vorgang offen; ein zweiter gleichzeitiger Versuch wird abgewiesen („läuft gerade schon“).
- Die TAN geht nur an die Bank. Ein Test durchsucht `settings`, `bank_zugang`, `bank_abruf`, `umsatz`,
  `umsatz_import` und `protokoll` nach TAN und PIN und findet keine.

**Geplanter Lauf wartet nie** (`bank.job`, Ablauf „bank“ in `cockpit/jobs.py`, Intervall 12 h): `starten(...,
mit_tan=False)`; will die Bank eine Freigabe, wird der Dialog geschlossen und `tan_noetig_seit` gesetzt. Der Ablauf
ist nur aktiv, wenn ein Bankzugang eingerichtet ist (`jobs.aktiv`).

**90 Tage** (`bank.status`, `bank.hinweise`): Nach einem Abruf mit TAN wird `letzte_freigabe` gesetzt. Ab 10
Resttagen (also ab Tag 80) erinnern Start- und Bankseite: „die Freigabe läuft in n Tagen ab“. Wartet die Bank auf
eine Freigabe, heißt der Hinweis „die Bank möchte eine Freigabe“. Ob eine echte Bank nach 90 Tagen wirklich fragt,
entscheidet die Bank; das Cockpit rechnet nur.

**TAN-Verfahren wird nie geraten** (`NurLesenBank.tan_einrichten`): Ist eines eingerichtet und bietet die Bank es
nicht an, Abbruch mit der Liste. Ist keines eingerichtet, wird nur das einzige Angebot genommen (ohne das
Einschritt-Verfahren 999); bei mehreren Abbruch mit Liste („Bitte ein TAN-Verfahren wählen …“). Dasselbe gilt für das
TAN-Medium.

**Umsatzzeilen** (`bank_fints.umsatz_aus`, `bank.zeile_aus`): Buchungstag ist `entry_date`, ersatzweise `date`;
Betrag mit Vorzeichen; ohne Buchungstag, mit anderer Währung als EUR, ohne lesbaren Betrag oder mit mehr als zwei
Nachkommastellen wird die Zeile nicht genommen, sondern als „nicht lesbar“ gezählt. Ein Saldo in anderer Währung
oder mit Bruchteilen von Cent wird nicht gespeichert.

**Doppelte**: über `csvimport.einfuegen`, also dieselbe Regel wie beim [[csv-import]] (Anzahl je Konto, Buchungstag,
Betrag). CSV und Bankabruf derselben Tage verdoppeln nichts.

**PIN nie in der Datenbank**: Die PIN liegt im Tresor als `bank_pin-<name>` (oder in `COCKPIT_BANK_PIN`, dann für
alle Zugänge). Sie wird bei jedem Abruf gelesen und nur an den Generator gegeben. Fehlermeldungen werden vor dem
Speichern von der PIN bereinigt und auf 300 Zeichen gekürzt. `bank_zugang.client_daten` hält die von der Bibliothek
zwischengespeicherten Bankparameter (`deconstruct(including_private=True)`); laut Docstring der Bibliothek
(python-fints 5.0.1) ohne PIN und ohne Verbindungsdaten. Das Logging der Bibliothek steht auf WARNING, weil es auf
DEBUG ganze Dialognachrichten schreibt.

**Demo**: Ein Demo-Datenordner spricht nie mit einer Bank; `bank._fabrik` nimmt dort `samples/bank_demo.ablauf`
(erfundene Bank, erste Anmeldung mit App-Freigabe, ein privates Konto nur gemeldet), die PIN ist ein Platzhalter.

## Daten

- `settings`, Schlüssel `bank:<name>`: Zugang (Anzeigename, Bankleitzahl, FinTS-Adresse nur https, Benutzer, Kunde,
  TAN-Verfahren, TAN-Medium). Geprüft von `bank.pruefen`.
- `bank_zugang`: `client_daten`, `letzte_freigabe`, `tan_noetig_seit`, `letzter_lauf`, `letzter_ok`,
  `letzter_fehler`. Nie PIN, nie TAN.
- `bank_abruf`: je Konto und Abruf `iban`, `von`, `bis`, `saldo_cent`, `saldo_datum`, `zeilen`, `neu`, `doppelt`,
  `fehler`.
- `umsatz`, `umsatz_import` über `csvimport.einfuegen` (Herkunft „Bank <name> von–bis“).
- `protokoll`: „bank_zugang“, „bank_abruf“ (Akteur System), „set_secret“ für die PIN (ohne Wert). Die volle IBAN
  steht nicht im Protokoll (Test).
- `job_lauf` für den geplanten Lauf.

## Grenzen und offene Punkte

- **Nicht gegen eine echte Bank gelaufen.** Der erste Live-Abruf ist Freigabepunkt F9 und hängt an der
  Produktregistrierung (F3). Wie eine echte Bank „decoupled“, Challenge-Texte und das 90-Tage-Fenster liefert, ist
  ungeprüft (siehe [[backlog]]).
- **Feldzuordnung python-fints 5.0.1 / mt-940 5.1.3**: Die installierten Versionen sind genau diese (geprüft am
  2026-12-02). Die Tests mit der echten Bibliothek liefen grün: Namen und Signaturen der Client-Methoden,
  `entry_date` als Buchungstag, Vorzeichen bei Betrag und Saldo. Nachgeprüft: Bei einer MT940-Zeile setzt mt-940 die
  Kontonummer der Gegenseite (Feld ?31) vor den Namen in `applicant_name`, `applicant_iban` bleibt leer. Damit hat
  ein Umsatz aus dem Bankabruf in der Regel eine leere `gegen_iban` und eine Gegenseite mit vorangestellter
  Kontonummer. Ob das die Zahlerregeln der [[mietkontrolle]] stört, ist nicht geprüft. Die Wege über camt
  (`applicant_iban`) und SEPA-Schlüsselwörter (`gvc_applicant_iban`) stehen nur im Docstring, nicht geprüft.
- `bank.job` meldet den Lauf nur dann als Fehler, wenn ein Teil „fehlgeschlagen“ oder „Tresor“ enthält. Abbrüche wie
  „Bitte ein TAN-Verfahren wählen“ oder „python-fints ist nicht installiert“ zählen damit als erfolgreicher Lauf;
  sichtbar bleiben sie nur über `letzter_fehler` und den Hinweis. Wahrscheinlich nicht gewollt (siehe [[backlog]]).
- Nicht gebaut: Bild-Verfahren (photoTAN/QR). Lehnt die Bank eine TAN ab, ist der Vorgang beendet und muss neu
  starten. Der Hinweis bei wartender Freigabe sagt immer „in der App freigeben“, auch bei getippter TAN.

## Tests

- `tests/test_bank.py` (am 2026-12-02 grün, nichts übersprungen): bekannte Konten, Saldo, Zeitraum, `client_daten`;
  CSV und Bank ohne Doppelte; decoupled und getippte TAN, nichts gespeichert; geplanter Lauf wartet nie; Verfall nach
  zehn Minuten; Fehler ohne PIN; Erinnerung ab Tag 80; Zeilen ohne Datum, Betrag oder Euro; Demo-Bank über die
  Seiten; Adapter gegen nachgebaute und, wenn installiert, echte Bibliothek; volle IBAN nicht im Protokoll.
- `tests/test_guards.py`: `test_no_module_that_could_send_or_start_a_process`, `test_bank_reader_never_pays`.

## Verwandte Seiten

- [[csv-import]]: der andere Weg in `umsatz`, gemeinsame Duplikatregel.
- [[mietkontrolle]]: Zuordnung der abgerufenen Umsätze.
- [[stammdaten]]: Konten mit IBAN und Abruf „FinTS“.
- [[backlog]]
