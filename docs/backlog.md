# Backlog

Offene Punkte: ungeprüfte Annahmen, Lücken, Widersprüche. Ein Punkt pro Befund, jeweils mit nächstem Schritt.
Erledigtes wandert nach unten unter „Erledigt“. Regeln: [CLAUDE.md](CLAUDE.md).

## 2026-12-02 (Doku-Lauf über M0–M9)

### Stammdaten, Verträge, Fristen
- **Ringprüfung ignoriert Gültigkeiten**, `hinweise()` zählt archivierte Halter mit ([stammdaten](pages/funktionen/stammdaten.md)). Nächster
  Schritt: beide auf den Stichtag ausrichten, Test.
- **Archivieren prüft keine abhängigen Zeilen**, es gibt kein Wiederherstellen. Nächster Schritt: Warnung bei
  Abhängigen, Entscheidung über Wiederherstellen.
- **Leere Antwort auf einen Prüfpunkt wird still verworfen.** Nächster Schritt: Fehler anzeigen.
- **lease-desk nicht erreichbar → Hinweise verschwinden still.** Nächster Schritt: Hinweis „lease-desk nicht
  erreichbar“, wenn Verträge eine `ld_doc_id` haben.
- **Storno einer Bedingung prüft nicht, ob sie zum Vertrag gehört.** Nächster Schritt: Prüfung und Test.
- **Indexmiete, Kündigungsfristen, Optionen, Kaution** werden aus lease-desk nicht übernommen. Nächster Schritt:
  entscheiden, ob Indexmiete für die Mietkontrolle gebraucht wird.
- **Offenlegung (§ 325 HGB) ohne Verschiebung**; Rechtsquellen in `fristen.yaml` nicht gegen die Gesetzestexte
  geprüft ([fristen-und-kalender](pages/funktionen/fristen-und-kalender.md)). Nächster Schritt: Primärquellen lesen, als `quellen` eintragen.
- **`fristen.setzen()` nimmt jeden Schlüssel** und ein „verschoben auf“ vor der gesetzlichen Frist. Nächster Schritt:
  prüfen.
- **Aufgabe über das allgemeine Formular erledigt → ohne `erledigt_am`.** Nächster Schritt: im Update setzen.
- **Kalender-Abo überträgt Kürzel und Aufgabentitel** an den Kalenderdienst. Nächster Schritt: entscheiden, ob das so
  bleiben darf.
- **Lauf „Fristen neu berechnen“ speichert nichts**; der Name führt in die Irre. Nächster Schritt: umbenennen.
- **`LAENDER` doppelt** (`stammdaten.py`, `feiertage.py`). Nächster Schritt: zusammenführen.

### Mieten, CSV, Bank
- **Kein Formular für Teilzahlungen bei Abfrage-Konten** ([mietkontrolle](pages/funktionen/mietkontrolle.md)). Nächster Schritt: entscheiden, ob es
  gebraucht wird.
- **Im Zweck genannter Monat außerhalb des Fensters** wird ignoriert, es kann ein anderer Monat vorgeschlagen werden.
  Nächster Schritt: dann keinen Vorschlag machen, Test.
- **„Ältester offener Monat“ nicht mit der Tilgungsreihenfolge des § 366 Abs. 2 BGB abgeglichen.** Nächster Schritt:
  Gesetzestext lesen.
- **„Bestätigen“ vertraut den versteckten Formularwerten**; „Alle bestätigen“ rechnet neu. Nächster Schritt: gegen
  `vorschlaege()` prüfen.
- **Fälligkeit ohne Wochenend-Verschiebung, nur 19 % USt, Bedingungswechsel erst ab Folgemonat.** Nächster Schritt:
  bewusst festhalten oder ändern.
- **CSV-Profil mit „Wertstellung“ statt „Buchungstag“** kann Dubletten mit dem Bankabruf erzeugen ([csv-import](pages/funktionen/csv-import.md)).
  Nächster Schritt: Warnung im Zuordnungsformular.
- **Gespeichertes Trennzeichen und Kodierung werden nicht genutzt.** Nächster Schritt: nutzen oder streichen.
- **MT940: Gegen-IBAN leer, Kontonummer vor dem Namen** ([bank-fints](pages/funktionen/bank-fints.md)). Nächster Schritt: prüfen, ob die
  Zahler-Regeln der Mietkontrolle solche Zeilen noch erkennen; ggf. in `umsatz_aus` trennen.
- **camt- und SEPA-Stichwort-Pfad ungetestet.** Nächster Schritt: Test mit erfundenem camt-Beispiel.
- **Keine echte Bank bisher**: Decoupled-Kennung, Texte, 90-Tage-Verhalten erst nach F3/F9 prüfbar.
- **Hinweis sagt immer „in der App freigeben“**, auch bei getippter TAN. Nächster Schritt: neutral formulieren.

### Eingang, KI, Mail
- **Bilder gehen vor Schwärzung und Injection-Prüfung zur Abschrift** (beides wirkt erst auf die Abschrift)
  ([eingang-und-karten](pages/funktionen/eingang-und-karten.md)). Meldung bei `ki-freigabe` am 02.12.2026 entsprechend korrigiert. Nächster Schritt:
  entscheiden, ob das so bleiben darf (das Abschrift-Modell hat keine Werkzeuge).
- **`ki.Claude` nicht gegen das installierte SDK getestet**; Quelle für `output_config`, Fallback-Beta und `effort`
  bei Haiku fehlt ([ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md)). Nächster Schritt: Namens-Test wie bei python-fints, Quelle notieren.
- **Cache speichert auch Ablehnungen und abgeschnittene Antworten; kein Leeren; Kosten immer zum Stufenpreis;
  Budget kann beim letzten Aufruf überschritten werden.** Nächster Schritt: nur vollständige Antworten cachen.
- **Falsche Werte, die keine Prüfung bemerkt** (Live-Lauf 22.12.2026, [goldset-und-messung](pages/funktionen/goldset-und-messung.md)): Skontofrist als
  Fälligkeit, Objekt aus Straßen- oder Kontonamen, Zweifelsmarke `⟦?…⟧` im Absender. Nächster Schritt: Prüfungen
  ergänzen, an den `dev`-Dokumenten bauen und neu messen.
- **`_norm` und die Bewertung entfernen „(erfunden)“** – eine Eigenheit der Beispieldaten im Produktionscode.
  Nächster Schritt: nur im Bewerter.
- **`COCKPIT_EVAL=1` wird gesetzt, aber nirgends gelesen.** Nächster Schritt: streichen.
- **Zu große Mails nirgends angezeigt**; späteres Zulassen holt sie ohne Größenprüfung ([mail-eingang](pages/funktionen/mail-eingang.md)). Nächster
  Schritt: anzeigen, Größe prüfen.
- **Zugelassene, noch nicht geholte Mails nach UIDVALIDITY-Wechsel** werden nie geholt. Nächster Schritt: über die
  Message-ID neu suchen.
- **Status `ignoriert` im Schema, nie geschrieben.** Nächster Schritt: streichen oder nutzen.

### Bücher und UStVA
- **Kz 86 (7 %) wird nie befüllt**, weil keine Quelle `ust7` erzeugt ([ustva](pages/funktionen/ustva.md)). Bewusst; erst nötig, wenn Belege
  ausgehender Rechnungen dazukommen.
- **Ist-Versteuerung bei von Hand gemeldeter Miete**: der Mietmonat steht für den unbekannten Zahltag.
- **Abrundung der Bemessungsgrundlage** nur als Lesart von „volle Euro (ohne Centbeträge)“; dass abgerundet werden
  darf, belegen nur Sekundärquellen (`notes/ustva-und-e-rechnung.md`).
- **E-Rechnung ab 2027/2028**: Vorsteuer aus einer sonstigen Rechnung, wo eine E-Rechnung Pflicht war, ist dem Grunde
  nach nicht abziehbar. Nächster Schritt: Format eingehender Rechnungen im Eingang erkennen und anzeigen.
- **UStVA-Katalog 2027** fehlt (Vordruck noch nicht veröffentlicht). Nächster Schritt: nach Veröffentlichung
  eintragen.
- **Startseite zählt Eingangs-, Mail-, Bücher- und UStVA-Hinweise nicht mit**, nur die Prüfliste zeigt sie. Nächster
  Schritt: Zählung vereinheitlichen.

### Jahreserklärungen (M10)
- **Prüfschritt offen: Rückrechnung von 2025** gegen die abgegebenen Erklärungen ([jahreserklaerungen](pages/funktionen/jahreserklaerungen.md)). Braucht
  echte Daten (F5). Nächster Schritt: nach der Übernahme der echten Daten.
- **Zehn-Tage-Regel (§ 11 Abs. 2 S. 2 EStG)** wendet das Cockpit nicht an; die im Januar gezahlte
  Dezember-Vorauszahlung gehört je nach Fälligkeit ins Vorjahr (H 11 EStH 2025, BFH X R 2/21). Die Angabe
  „an das Finanzamt gezahlte USt“ musst du entsprechend eintragen. Nächster Schritt: Hinweis am Eingabefeld.
- **FE-V-Objekt ohne Kennzahlen, zwei Zeilen ohne Nummer; Vordrucke 2026 (Anlage V, Feststellung) nicht gefunden.**
  Nächster Schritt: amtliche Vordrucke suchen, sobald veröffentlicht; Kennzahlen nachtragen.
- **Zeilen der Einkommensteuer für Anteile und Handel nicht recherchiert**; die Personenübersicht zeigt Beträge ohne
  Zeile. Nächster Schritt: Anlage V (Beteiligungen) und die passende Anlage für die Einkunftsart recherchieren.
- **Anlage FB, ESt 1 B, Erhaltungsaufwand auf mehrere Jahre, AfA bewegliche Güter, § 15a** nicht gebaut.

### Überblick und Frag Claude (M11)
- **Prüfschritt offen**: zehn echte Fragen, davon zwei ohne Antwort in den Daten; drei Kennzahlen von Hand
  nachrechnen ([ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md)). Braucht echte Daten und den API-Schlüssel.
- **Nicht gebaut**: Darlehen und Zinsbindung (P13), Zahlungspünktlichkeit je Mieter.
  Nächster Schritt: Darlehen erst, wenn P13 geklärt ist; Pünktlichkeit aus Zahltag gegen Fälligkeitstag.
- **Instandhaltung je m² teilt durch die Fläche aller Einheiten**, auch leerer. Nächster Schritt: beim Prüfschritt
  entscheiden, ob das so gewollt ist.
- **Vermögen der Personen ohne Darlehen und ohne Bewertung der Gesellschaften**: durchgerechneter Anteil ×
  Wertansatz. Nächster Schritt: mit Darlehen (P13) ergänzen; bis dahin steht der Vorbehalt auf der Seite.
- **Zahlenprüfung ist ziffergleich**: Eine richtig gerundete Zahl gilt als unbelegt, eine Zahl aus der Frage oder eine
  am falschen Ding als belegt. Nächster Schritt: nach dem
  Prüfschritt entscheiden, ob das zu streng ist.

### Markt und n8n (M12)
- **GENESIS ohne Parser**: Verbraucherpreisindex und Häuserpreisindex werden nur als Datei gespeichert
  (`markt-roh/`), bis ein Parser an einer echten Antwort gebaut ist ([markt](pages/funktionen/markt.md)). Nächster Schritt: GENESIS-Konto und
  Token anlegen (du selbst), in n8n eintragen, den Prüflauf einmal starten, dann den Parser an der gespeicherten
  Antwort bauen.
- **Bundesweite Nettokaltmieten-Reihe** (GENESIS, Merkmal und Schlüssel) nicht verifiziert. Nächster Schritt: mit dem
  Token `catalogue/tables` bzw. `metadata/table` abfragen.
- **Hamburger Mietenspiegel und Bodenrichtwerte nur von Hand**; im Portal ist jede Fassung ein neues Paket. Nächster
  Schritt: entscheiden, ob ein automatischer Abruf über CKAN (`latestVersion`) den Aufwand lohnt.
- **Eingang, Mail, Bank und Markt nicht importiert**; GENESIS-Anfrage mit Token ungeprüft. Nächster Schritt:
  importieren, sobald API-Schlüssel, Postfach, FinTS und Token stehen.
- **Wächter noch ohne echten Ausfall**. Nächster Schritt: Cockpit einmal über fünf nach der vollen Stunde beendet
  lassen und beide Nachrichten abwarten.
- **Indexmiete**: Mit dem Verbraucherpreisindex ließe sich die mögliche Anpassung einer Indexmiete zeigen. Nächster
  Schritt: nach dem GENESIS-Parser, als Hinweis ohne Rechtswertung.
- **Frag Claude kennt die Marktwerte nicht** (kein Werkzeug). Nächster Schritt: bei Bedarf ein siebtes lesendes
  Werkzeug.
- **Spannen nur je Objekt, nicht je Einheit**; ein Mietenspiegel passt oft nur zu einer Wohnung. Nächster Schritt:
  beim ersten echten Vergleich entscheiden.

### Grundregeln und Wächter
- **Regel 6**: dass Funnel aus bleibt, ist nur ein Handgriff in `notes/tailscale.md`.
- **pypdf und Pillow nicht per Wächtertest auf eine Datei beschränkt; kein Test, dass alte Migrationen unverändert
  bleiben.** Nächster Schritt: beide Tests ergänzen.
- **Wortlaut der neun Grundregeln** steht nur im privaten Plan; [grundregeln](pages/referenz/grundregeln.md) gibt ihn sinngemäß wieder.

### Code-Pflege
- **`paths.current(expect_kind=…)` wird nirgends benutzt.** Nächster Schritt: nutzen oder streichen.

## Erledigt

- 2026-12-25 – Durchsicht der öffentlichen Texte: Aussagen der README zu Datenfluss, Backup und Prüfungen berichtigt,
  veraltete Doku-Stellen nachgezogen, Wiki-Links im Export als Markdown-Links ([demo](pages/system/demo.md)).
- 2026-12-25 – Der Mailserver hat keine Vorgabe mehr, `--host` ist Pflicht ([mail-eingang](pages/funktionen/mail-eingang.md)).
- 2026-12-25 – Kostenlose Messläufe speichern nur noch mit `--speichern`; vorher ließ schon ein Probelauf den Test der
  README-Tabelle scheitern ([goldset-und-messung](pages/funktionen/goldset-und-messung.md)).
- 2026-12-24 – Demo `property-cockpit` öffentlich (F14) ([demo](pages/system/demo.md)).
- 2026-12-24 – Angenommene Belege lassen sich mit Grund stornieren: Buchung storniert, Kontoumsatz frei, Karte wieder
  offen, Hinweis auf eine betroffene Voranmeldung ([buecher](pages/funktionen/buecher.md)).
- 2026-12-23 – Mietstufen, die ein akzeptierter Nachtrag aufhebt, werden nicht mehr vorgeschlagen
  ([vertraege-und-lease-desk](pages/funktionen/vertraege-und-lease-desk.md)).
- 2026-12-23 – `vertraege.update()` ist partiell: Ein fehlendes Feld behält seinen Wert, ein leeres wird geleert.
- 2026-12-23 – „Keine Miete“ lässt sich mit Grund zurücknehmen; abgelegte Eingänge stehen unter /mieten
  ([mietkontrolle](pages/funktionen/mietkontrolle.md)).
- 2026-12-23 – Upload: Eine fehlerhafte Datei hält die übrigen nicht mehr auf; Dateien über 50, leere und abgeschnittene
  Bilder werden gemeldet ([eingang-und-karten](pages/funktionen/eingang-und-karten.md)).
- 2026-12-23 – Karte sagt bei Fotos und Scans, dass das Bild zur Abschrift an ein Modell ging.
- 2026-12-23 – Seitenaufrufe schreiben keine Buchungen mehr: Die App zieht die Bücher beim Start und nach jeder
  schreibenden Anfrage nach ([buecher](pages/funktionen/buecher.md)).
- 2026-12-23 – Abläufe Fristen und Backup laufen aus n8n, beide veröffentlicht ([ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md)).
- 2026-12-23 – Telegram: Tagesübersicht im Testlauf angekommen, sie und der Wächter in n8n veröffentlicht
  ([ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md)).
- 2026-12-23 – Erster Commit der Demo (F13), Remote und Push (F14, zunächst privat) ([demo](pages/system/demo.md)).
- 2026-12-23 – Kanal für Tagesübersicht und Wächter: Telegram, nur ausgehend, nur Anzahlen ([ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md)).
- 2026-12-22 – Live-Messung des Eingangs gelaufen: 94,4 % der Felder richtig, 0,23 USD ([goldset-und-messung](pages/funktionen/goldset-und-messung.md)).
- 2026-12-22 – Drei Bildschirmfotos aus der Demo in der README ([demo](pages/system/demo.md)).
- 2026-12-22 – `run_inbox --max-usd` galt je Dokument statt für den ganzen Lauf: `Gedeckelt`, Test ergänzt
  ([goldset-und-messung](pages/funktionen/goldset-und-messung.md)).

- 2026-12-15 – Minijob-Termine (Beitragsnachweis, Zahlung, Jahresmeldungen) im Fristenkatalog, gegen die amtliche
  Tabelle 2026/2027 getestet ([fristen-und-kalender](pages/funktionen/fristen-und-kalender.md)).
- 2026-12-15 – `Image.getdata` (fällt mit Pillow 14 weg) ersetzt; Upload-Formulare im Eingang und bei
  mail-to-ledger schließen ihre temporären Dateien. Die Testausgabe hat keine Warnungen mehr.

- 2026-12-03 – n8n gestartet; aus dem Container erreicht `host.docker.internal` die nur auf 127.0.0.1 lauschende App.
  Dabei gefunden: `/healthz` lehnte diesen Host ab, der Wächter hätte stündlich Alarm geschlagen; behoben, Test.

- 2026-12-03 – Regel 8 (Marktdaten) jetzt im Code durchgesetzt: Katalog als einzige Tür, Portale abgewiesen, Tests
  ([markt](pages/funktionen/markt.md)).
- 2026-12-03 – n8n-Vorlage gab Workflows über `$env` Zugriff auf alle Variablen des Containers: Geheimnisse jetzt als
  n8n-Credentials, `$env` bleibt gesperrt, Test prüft es.

- 2026-12-03 – M11: Wertansätze, Bruttorendite, Instandhaltung je m², Laufzeiten und nächste Anpassung, Maßnahmen,
  Personen nebeneinander gebaut ([ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md)).
- 2026-12-03 – Eingabefelder ohne `type` hatten kein Styling (u. a. Angaben, Vorsteuer-Anteil): CSS-Regel ergänzt.
- 2026-12-03 – Objektbericht zeigte den Eigentümeranteil mit doppeltem Prozentzeichen: behoben, Test prüft es.

- 2026-12-02 – Tailscale-Login-Sperre ließ sich mit `Host: localhost` umgehen: Ausnahme entfernt, Test ergänzt.
- 2026-12-02 – Geplanter Bankabruf meldete Erfolg bei Abbrüchen ohne „fehlgeschlagen“ im Text: jeder Abbruch außer
  „Freigabe nötig“ ist jetzt ein Fehler, Test ergänzt.
- 2026-12-02 – `.gitignore` schloss `docs/CLAUDE.md` aus: auf `/CLAUDE.md` beschränkt.
- 2026-12-02 – Veraltete Docstrings (`csvimport.py` Dubletten, `cli.py` Befehle, `paths.py`, `ki.py` Demo,
  `test_guards.py`) und `deploy/n8n/README.md` (Abläufe) korrigiert.
- 2026-12-02 – Quellen zu E-Rechnung und UStVA-Upload fehlten im Repo: `notes/ustva-und-e-rechnung.md`.

