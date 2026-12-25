# Log

Chronologisch, nur anhängen, älteste Einträge oben. Format siehe [CLAUDE.md](CLAUDE.md). Die Einträge bis M9 sind am
02.12.2026 aus den Commit-Nachrichten nachgetragen; Details stehen dort und auf den verlinkten Seiten.

## [2026-12-02] meilenstein | M0 Fundament und Sicherheit

- Datenordner nur außerhalb jedes Git-Repos, Markierungsdatei trennt echt und Demo; echte Daten in SQLCipher mit
  zufälligem Schlüssel je Datenordner im Tresor; Geheimnisse aus Umgebung, Datei oder Tresor.
- Protokoll nur anhängend (Datenbank-Trigger); Login mit Sperre, Host- und Origin-Prüfung, strenge CSP;
  verschlüsseltes Backup mit Wiederherstellungsprobe.
- Entscheidung: Referrer-Policy `same-origin`, weil `no-referrer` Browser `Origin: null` senden ließ und das
  Login-Formular brach.
- Seiten: [architektur](pages/system/architektur.md), [sicherheit-und-zugang](pages/system/sicherheit-und-zugang.md), [datenordner-und-geheimnisse](pages/system/datenordner-und-geheimnisse.md), [datenbank](pages/system/datenbank.md),
  [backup-und-wiederherstellung](pages/system/backup-und-wiederherstellung.md), [tests-und-ci](pages/system/tests-und-ci.md). Commit e30d680.

## [2026-12-02] meilenstein | M1 Stammdaten

- Leere Felder heißen „unklar“; nichts wird gelöscht, nur archiviert. Beteiligungen und USt-Option nie überschrieben,
  sondern mit Gültigkeit fortgeschrieben; Anteile je Objekt und Stichtag berechnet.
- Entscheidung: Ringbeteiligungen werden abgelehnt, direkt und mittelbar dasselbe Ziel zu halten ist erlaubt.
- Korrektur aus dem Browser: Quote 100 wurde als „1E+2“ gespeichert.
- Seite: [stammdaten](pages/funktionen/stammdaten.md). Commit 1f92d2e.

## [2026-12-02] meilenstein | M2 Verträge und lease-desk

- Verträge mit datierten Bedingungen; lease-desk nur lesend (`mode=ro`, Schema-Prüfung); übernommen wird nur, was
  lease-desk akzeptiert hat, mit Zitat, Seite und Datei-Hash.
- Entscheidung: Ein vom Eigentümer in lease-desk korrigierter Wert gilt nie durch das ursprüngliche Zitat des Modells
  als belegt.
- Entscheidung: Verschachtelte Transaktionen schließen sich der äußeren an, damit ein fehlgeschlagener Vertrag keinen
  halben Mieter zurücklässt.
- Seite: [vertraege-und-lease-desk](pages/funktionen/vertraege-und-lease-desk.md). Commit 47ca699.

## [2026-12-02] meilenstein | M3 Fristen, Aufgaben, Kalender

- Fristen im Code aus Stammdaten und Regelkatalog mit Rechtsquelle; Verschiebung nach § 108 Abs. 3 AO mit den
  Feiertagen des Landes; interner Zieltermin; Kalender-Abo hinter geheimer URL; signierter Auslöser für n8n.
- Entscheidung: Fristen vor Beginn der Verfolgung heißen nicht „überfällig“ (das Cockpit kann nicht wissen, ob sie
  eingehalten wurden).
- Seiten: [fristen-und-kalender](pages/funktionen/fristen-und-kalender.md), [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md). Commit 0a6947e.

## [2026-12-02] meilenstein | M4 Mietkontrolle

- Soll aus den Bedingungen am Monatsersten; Vorschläge nur bei bekanntem Zahler und exaktem Betrag; nichts zählt vor
  der Bestätigung; Ja/Nein-Abfrage für Konten ohne Import.
- Entscheidung: Die Mietkontrolle beginnt an einem eingestellten Monat, weil Monate ohne Auszug sonst als unbezahlt
  galten und die erste Zahlung im falschen Monat gelandet wäre.
- Entscheidung: POST-Seiten leiten um, damit ein Neuladen keinen Lauf und keine Bestätigung wiederholt.
- Seiten: [mietkontrolle](pages/funktionen/mietkontrolle.md), [csv-import](pages/funktionen/csv-import.md). Commit 3ee785a.

## [2026-12-02] meilenstein | M5 Handy und HTTPS hinter Tailscale

- Startseite „Heute“, Tab-Leiste unter 760 px ohne JavaScript, breite Tabellen als Karten; optionaler
  Tailscale-Login-Zwang; Secure-Cookie und HSTS per Schalter; Startskript, das nichts Geheimnisähnliches lädt.
- Seiten: [sicherheit-und-zugang](pages/system/sicherheit-und-zugang.md), [befehle](pages/referenz/befehle.md). Commit d9f0950.

## [2026-12-02] entscheidung | Goldset vor dem Eingangscode gesperrt

- 30 erfundene Dokumente mit erwartetem Vorschlag und bewussten Fallen; SHA-256 in `GOLDSET.lock`, ein Test schlägt
  fehl, wenn sich das Goldset ohne neue Sperre ändert. Grund: Die Messung darf nicht nachträglich an den Code
  angepasst werden.
- Seite: [goldset-und-messung](pages/funktionen/goldset-und-messung.md). Commit fc7f10b.

## [2026-12-02] meilenstein | M6 Eingang mit geprüften KI-Stufen

- Regeln → Haiku → Sonnet → Opus → Prüfliste; Modelle ohne Werkzeuge, festes JSON-Schema; das Modell zitiert, der
  Code findet das Zitat im Dokument und liest den Wert selbst; Objekte findet der Code.
- Entscheidung: Dokumente, die KI-Systeme ansprechen, gehen nie an ein Modell.
- Entscheidung: KI nur nach ausdrücklicher Freigabe je Datenordner (F7) und mit Schlüssel im Tresor.
- Orakel-Lauf: verliert nur die zwei Werte des Injection-Dokuments, das absichtlich nie gesendet wird.
- Seiten: [eingang-und-karten](pages/funktionen/eingang-und-karten.md), [ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md), [goldset-und-messung](pages/funktionen/goldset-und-messung.md). Commit 298c301.

## [2026-12-02] meilenstein | M7 Mail nur lesend

- Tür zur IMAP-Verbindung lässt nur lesende Befehle durch; unbekannte Absender nur als Kopfzeile, ignorierte ohne
  Spur; Antwortentwürfe nur als Text zum Kopieren.
- Seite: [mail-eingang](pages/funktionen/mail-eingang.md). Commit fe0b5b3.

## [2026-12-02] meilenstein | M8 Bank über FinTS, nur lesend

- python-fints 5.0.1 in genau einer Datei hinter einer Lese-Tür; nur bekannte IBANs; TAN-Vorgang nur im Speicher.
- Entscheidung: Dubletten werden über die Anzahl je Konto, Buchungstag und Betrag erkannt, weil CSV-Export und FinTS
  Namen und Zweck verschieden schreiben. Gilt jetzt auch für den CSV-Import.
- Entscheidung: Kein TAN-Verfahren wird geraten; bietet die Bank mehrere an, bricht der Abruf mit der Liste ab.
- Feldzuordnung gegen die installierte Bibliothek geprüft (Buchungstag = `entry_date`).
- Seiten: [bank-fints](pages/funktionen/bank-fints.md), [csv-import](pages/funktionen/csv-import.md). Commit 525e0cd.

## [2026-12-02] meilenstein | M9 Bücher und UStVA-Vorbereitung

- Buchungen nur aus bestätigten Quellen, nie geändert, nur storniert und ersetzt; Vorsteuer nur in eindeutigen Fällen
  automatisch, sonst Frage mit Prozentangabe des Eigentümers.
- Entscheidung: Soll- oder Ist-Versteuerung ist ein Feld am Steuerkonto; ohne Angabe kein Entwurf.
- Entscheidung: Kennzahlenkatalog nur mit Primärquelle (BMF-Schreiben vom 29.12.2025, Vordruck 2026); für 2027 liegt
  noch keiner vor, also kein Entwurf.
- Entscheidung: Kein XML-Export, weil die Formatbeschreibung nur im ELSTER-Entwicklerbereich liegt.
- Prüfpunkt E-Rechnung mit Quellen geklärt, siehe [externe-quellen](pages/referenz/externe-quellen.md).
- Seiten: [buecher](pages/funktionen/buecher.md), [ustva](pages/funktionen/ustva.md). Commit 77eccf3.

## [2026-12-02] doku | docs/ nach dem Wiki-Muster angelegt

- `docs/CLAUDE.md` (Regeln), `index.md`, `log.md`, `backlog.md` und die Seiten unter `pages/system`,
  `pages/funktionen`, `pages/referenz`, jede am Code geprüft; Befunde dabei in [backlog.md](backlog.md).
- README auf den Stand von M9 gebracht.

## [2026-12-02] korrektur | Befunde des Doku-Laufs

- Tailscale-Login-Sperre ließ sich mit selbst gesetztem `Host: localhost` umgehen; die Ausnahme für „lokal“ ist
  entfernt, bei gesetztem `COCKPIT_TAILSCALE_LOGIN` braucht jede Anfrage den Login, auch am PC. Seiten:
  [sicherheit-und-zugang](pages/system/sicherheit-und-zugang.md).
- Geplanter Bankabruf meldete manche Abbrüche als Erfolg; jetzt ist jeder Abbruch außer „Freigabe nötig“ ein Fehler.
- `.gitignore` schloss `docs/CLAUDE.md` aus; veraltete Docstrings korrigiert; Quellen zu E-Rechnung und UStVA-Upload
  nach `notes/ustva-und-e-rechnung.md`; echte Bezüge aus Notiz, Test und Docstring entfernt.
- Alle übrigen Befunde in [backlog](backlog.md).

## [2026-12-02] meilenstein | M10 Jahreserklärungen (erster Teil)

- Belege bekommen einen Zahltag (von Hand oder gewählter Kontoumsatz); Vorsteuer bleibt beim Rechnungsdatum.
- Arbeitsblätter USt 2 A (2025, 2026), Anlage V (2025) und FE-V-Objekt (2025, ohne Kennzahlen) mit Herleitung je
  Zeile, Bestätigen und Übermittelt.
- Entscheidung: AfA, Werbungskosten-Art je Kategorie und Umsatzsteuer-Zahlungen an und vom Finanzamt sind Angaben
  des Eigentümers mit Begründung; der Code wertet nicht.
- Entscheidung: Verteilung nur bei ganzjährig gleichen Beteiligungen, sonst Frage.
- Entscheidung: Werbungskosten brutto mit enthaltener Vorsteuer in eigener Zeile, wie die Anlage V 2025 fragt.
- Entscheidung: keine Rundung auf volle Euro in den Jahresblättern, weil keine Rundungsregel gelesen wurde.
- Seiten: [jahreserklaerungen](pages/funktionen/jahreserklaerungen.md), [buecher](pages/funktionen/buecher.md), [datenbank](pages/system/datenbank.md), [externe-quellen](pages/referenz/externe-quellen.md).

## [2026-12-02] meilenstein | M10 Jahreserklärungen (zweiter Teil)

- Einkünfte je Person: eigene Anlagen V, Anteile aus bestätigten Feststellungen, Handel aus mail-to-ledger.
- Entscheidung: mail-to-ledger wird nur über seine Jahres-CSV angebunden, mit exakter Kopfzeile; seine Datenbank
  liest das Cockpit nicht. Die Einkunftsart ist eine Angabe des Eigentümers.
- Exportpaket je Rechtsträger und Jahr als unverschlüsselte ZIP zum Herunterladen, mit Hinweis darauf; nur Dateien
  aus dem Datenordner.
- Seiten: [jahreserklaerungen](pages/funktionen/jahreserklaerungen.md), [datenbank](pages/system/datenbank.md).

## [2026-12-02] meilenstein | M11 Überblick und Frag Claude (erster Teil)

- Kennzahlen je Objekt mit Vorbehalten, Verlauf der Mieteingänge als SVG ohne JavaScript, Objektbericht.
- Entscheidung: Frag Claude über eine manuelle Tool-Schleife der Messages-API statt Managed Agents, weil Daten und
  Werkzeuge lokal bleiben müssen (schreibgeschützte Datenbank im Datenordner); eigenes Modul `ki_frage.py` als
  zweite und letzte Datei mit dem SDK, `ki.py` bleibt ohne Werkzeuge.
- Entscheidung: Zahlen der Antwort müssen ziffergleich in Werkzeug-Ergebnis oder Frage stehen, sonst „Steht nicht
  in den Daten.“; gerundete Zahlen fallen damit durch (bewusst streng).
- Seiten: [ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md), [ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md).
- Commit `d361728`.

## [2026-12-03] meilenstein | M11 Überblick und Frag Claude (zweiter Teil)

- Migration 13: `wertansatz`, `massnahme`, `beleg.massnahme_id`. Neues Modul `objektwerte.py`.
- Bruttorendite, Instandhaltung je m² (Vorjahr und laufendes Jahr), Laufzeit und nächste Mietanpassung je Vertrag,
  Maßnahmen mit Belegzuordnung, Personen nebeneinander; sechstes Werkzeug `kennzahlen` für Frag Claude.
- Entscheidung: Instandhaltung folgt der Kategorie des Belegs (`kategorie_zeile`, wie in der Anlage V), nicht der
  Art einer Maßnahme, damit es eine Wahrheit gibt; gezählt ohne abziehbare Vorsteuer, weil das die getragenen Kosten
  sind.
- Entscheidung: die Steuer einer Person ist eine Angabe aus dem Bescheid (`est_festgesetzt`); das Cockpit rechnet
  keine Einkommensteuer (Grundregel 7).
- Entscheidung: Vermögen = durchgerechneter Anteil × Wertansatz, ohne Darlehen; fehlt etwas, ist die Summe als
  unvollständig markiert statt geschätzt.
- Nebenbei behoben: Eingabefelder ohne `type` ohne Styling; doppeltes Prozentzeichen im Objektbericht.
- Seiten: [ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md), [datenbank](pages/system/datenbank.md), [grundregeln](pages/referenz/grundregeln.md).
- Commit `9e52c28`.

## [2026-12-03] meilenstein | M12 Markt und n8n

- Migration 14: `marktpunkt`, `markt_abruf`. Neue Module `markt.py`, `web_markt.py`, Katalog `config/markt.yaml`,
  Seite `/markt` mit Spannen- und Liniendiagrammen; Hooks für Marktlieferung und Tagesübersicht; acht
  n8n-Workflows aus `deploy/n8n/workflows_bauen.py`. Recherche in `notes/marktdaten.md`.
- Entscheidung: n8n holt nur die Rohantwort, die App parst und prüft (Plan 1.3: Einlesen in getestetem Code).
- Entscheidung: signiert wird der SHA-256 des Inhalts, nicht die Anfrage-Bytes, damit n8n das JSON frei schreiben darf.
- Entscheidung: GENESIS-Antworten werden gespeichert statt geraten, bis ein Parser an einer echten Antwort gebaut ist;
  die Kreuztabellen wechseln ihren Aufbau je Tabelle.
- Entscheidung: Geheimnisse in n8n als Credentials (Crypto, Header Auth) statt Umgebungsvariablen; `$env` bleibt
  gesperrt. n8n-Version 3.4.3 statt 2.49.9 (noch nie gestartet, das Upgrade 2→3 wäre einseitig).
- Entscheidung: Bundesbank-Wohnimmobilienpreise nicht im Katalog (lizenzierte Daten Dritter).
- Seiten: [markt](pages/funktionen/markt.md), [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md), [grundregeln](pages/referenz/grundregeln.md), [datenbank](pages/system/datenbank.md), [externe-quellen](pages/referenz/externe-quellen.md), [demo](pages/system/demo.md).
- Commit `386b501`.

## [2026-12-03] meilenstein | M13 Server (vorbereitet) und n8n gestartet

- n8n 3.4.3 auf dem Desktop gestartet (Freigabe des Eigentümers); Erreichbarkeit der App aus dem Container geprüft;
  `/healthz` nimmt jetzt auch die Hook-Hosts an (Wächter).
- Server vorbereitet, nicht eingerichtet: `deploy/server/` (Unit, Einstellungen, Einrichtung, LUKS-Volume,
  Geheimnisse, Ausrollen), n8n-Variante im Host-Netz mit eigenen Workflows, `restore --schluessel-an-pipe`.
  Recherche in `notes/server.md`.
- Entscheidung (Vorschlag, F12 offen): Daten, Backups, n8n und alle `.cred`-Dateien auf einem LUKS-Volume, das nach
  jedem Neustart von Hand entsperrt wird; kein Anbieter verschlüsselt VPS-Platten, und ein Schlüssel auf dem Server
  höbe die Verschlüsselung auf. Geheimnisse mit `systemd-creds` statt Keyring (kein Tresor ohne Sitzung).
- Entscheidung: Ausrollen per `git archive` über Tailscale-SSH, weil es kein Remote-Repo gibt.
- Seiten: [server](pages/system/server.md), [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md), [backup-und-wiederherstellung](pages/system/backup-und-wiederherstellung.md), [datenordner-und-geheimnisse](pages/system/datenordner-und-geheimnisse.md),
  [befehle](pages/referenz/befehle.md), [grundregeln](pages/referenz/grundregeln.md), [sicherheit-und-zugang](pages/system/sicherheit-und-zugang.md), [externe-quellen](pages/referenz/externe-quellen.md).
- Commit `094d50e`.

## [2026-12-03] meilenstein | M6b Demo-Export (vorbereitet)

- `DEMO_ALLOWLIST.txt` und `scripts/export_demo.py` (privat) nach dem Verfahren von lease-desk; `scripts/check_pii.py`
  (öffentlich, auch in CI); README auf Stand M13 mit Messtabelle aus `eval/readme_tabelle.py`.
- Entscheidung: `--out` committet nie; der erste Commit ist ein eigener Schritt nach der Freigabe F13, und jeder
  Commit braucht einen sauberen Namens-Scan mit der privaten Verbotsliste.
- Entscheidung: fast alles wird öffentlich (App, Tests, Messung, Doku, Notizen, Bereitstellung), weil es von Anfang
  an nur erfundene Daten enthält; privat bleiben Plan, Zeiterfassung, Allow-List und Export-Skript.
- Entscheidung zu n8n: das Cockpit nutzt sein eigenes n8n (Port 5690), nicht das von Job-Radar (5678), damit das
  Webhook-Geheimnis keinem fremden Workflow erreichbar ist und n8n allein auf den Server ziehen kann.
- Seiten: [demo](pages/system/demo.md), [tests-und-ci](pages/system/tests-und-ci.md).

## [2026-12-22] doku | README und Bildschirmfotos für den Demo-Export

- README: kurzer Einstieg, drei Bildschirmfotos aus der Demo, Abschnitt „Limits“.
- Korrektur: `run_inbox --max-usd` wurde jedem Dokument neu gewährt; jetzt deckelt `Gedeckelt` den ganzen Lauf.
- Private Blöcke in `docs/` (Markierung `privat`) und zwei Notizen kommen nicht mehr in den Demo-Export.
- Live-Messung (`record`, Split `test`): 187 von 198 Feldern richtig, 8 falsch, 3 fehlen; 0,228 USD. Aufnahmen in
  `eval/recordings/`.
- Seiten: [demo](pages/system/demo.md), [goldset-und-messung](pages/funktionen/goldset-und-messung.md), [befehle](pages/referenz/befehle.md), [eingang-und-karten](pages/funktionen/eingang-und-karten.md), [ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md).

## [2026-12-23] entscheidung | Telegram für Tagesübersicht und Wächter

- Kanal ist ein eigener Telegram-Bot über n8n, nur ausgehend: Anzahlen und „App antwortet nicht / läuft wieder“. Keine
  Befehle an den Bot, weil sonst ein fremder Dienst Zugang zum Cockpit bekäme.
- Der Wächter meldet nur Wechsel, nicht jede Stunde. Gesendet wurde noch nichts.
- Seiten: [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md).

## [2026-12-23] meilenstein | M6b: Demo im privaten GitHub-Repo

- Verbotsliste abgesegnet, erster Commit und Push nach Freigabe; CI unter Ubuntu und Windows grün. Sichtbarkeit steht
  noch aus.
- Seiten: [demo](pages/system/demo.md).

## [2026-12-23] meilenstein | Tagesübersicht und Wächter laufen über Telegram

- Der Eigentümer hat Bot, Zugangsdaten und Webhook-Geheimnis angelegt; die Übersicht kam im Testlauf an, beide
  Workflows sind veröffentlicht. Import in n8n 3.4.3 und signierter Aufruf damit erstmals am laufenden System belegt.
- Seiten: [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md).

## [2026-12-23] meilenstein | Fristen und Backup laufen aus n8n

- Beide Abläufe liefen im Testlauf durch und sind veröffentlicht; das Backup hat eine neue Datei angelegt.
- Seiten: [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md).

## [2026-12-23] korrektur | Fehler aus dem Backlog behoben

- Aufgehobene Mietstufen, partielles Ändern von Verträgen, „keine Miete“ zurücknehmen, Uploads mit Fehlern, Hinweis zur
  Abschrift auf der Karte: je mit Test, der auf dem alten Stand fehlschlägt.
- Entscheidung: Die Bücher werden an einer Stelle nachgezogen (App-Start und nach jeder schreibenden Anfrage) statt beim
  Lesen, weil ein Seitenaufruf keine Daten ändern soll.
- Seiten: [vertraege-und-lease-desk](pages/funktionen/vertraege-und-lease-desk.md), [mietkontrolle](pages/funktionen/mietkontrolle.md), [eingang-und-karten](pages/funktionen/eingang-und-karten.md), [buecher](pages/funktionen/buecher.md), [ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md).

## [2026-12-24] entscheidung | Belegstorno

- Vom Eigentümer entschieden: Die Karte kommt zurück in den Eingang (dieselbe Datei lässt sich nicht neu hochladen), ein
  gewählter Kontoumsatz wird frei, das Storno ist auch nach einer Voranmeldung erlaubt und nennt sie.
- Seiten: [buecher](pages/funktionen/buecher.md), [eingang-und-karten](pages/funktionen/eingang-und-karten.md).

## [2026-12-24] meilenstein | Demo öffentlich

- Vom Eigentümer freigegeben (F14). Vorher Dateien, Git-Verlauf und CI-Protokolle gegen die Verbotsliste geprüft, ohne
  echten Treffer; danach Seite, README und Bilder ohne Anmeldung abgerufen.
- Seiten: [demo](pages/system/demo.md).

## [2026-12-25] korrektur | Öffentliche Texte durchgesehen

- Zwei Prüfläufe über das öffentliche Repo, Befunde am Code nachgeprüft. Falsch waren vor allem: „Nichts verlässt das
  Cockpit ohne Bestätigung“ (nach der KI-Freigabe gehen Dokumente ohne Einzelbestätigung an die API) und im Eintrag zu
  M6 „gehen nie an ein Modell“: Das gilt für Texte; Fotos und Scans liest erst das Abschrift-Modell, danach greift die
  Regel.
- Entscheidung: Der Mailserver hat keine Vorgabe mehr, `start-cockpit.ps1` keinen festen Pfad.
- Entscheidung: Nur der bezahlte Messlauf wird ungefragt gespeichert, weil die README-Tabelle aus den gespeicherten
  Läufen entsteht.
- Entscheidung: Die Doku bleibt bei Wiki-Links, der Export macht Markdown-Links daraus.
- „Mehr“ steht jetzt auch in der oberen Navigation: Überblick, Steuer, Bücher und Frag Claude waren am Desktop nicht
  verlinkt. Der Vorschlagsgrund „ältester offener Monat“ nennt keinen Paragrafen mehr, weil er nicht geprüft ist.
- Seiten: [demo](pages/system/demo.md), [mail-eingang](pages/funktionen/mail-eingang.md), [goldset-und-messung](pages/funktionen/goldset-und-messung.md), [mietkontrolle](pages/funktionen/mietkontrolle.md), [architektur](pages/system/architektur.md), [tests-und-ci](pages/system/tests-und-ci.md),
  [ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md), [befehle](pages/referenz/befehle.md), [grundregeln](pages/referenz/grundregeln.md), [externe-quellen](pages/referenz/externe-quellen.md).
