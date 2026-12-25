# Index

Katalog aller Seiten unter `pages/`, nach Ordner, darin alphabetisch. Zuerst hier nachsehen, dann in die Seiten,
erst dann in den Code. Regeln: [CLAUDE.md](CLAUDE.md) · Verlauf: [log.md](log.md) · Offenes: [backlog.md](backlog.md)

**Kürzel in Doku und Code**: M0 bis M14 sind Meilensteine, F1 bis F14 Freigaben des Eigentümers (F7 etwa: Dokumente
dürfen an die Anthropic-API), P1 bis P18 seine offenen Sachfragen, G01 bis G30 die Dokumente des Goldsets. „PLAN“ ist
der private Bauplan; er wird nicht veröffentlicht, ebenso wenig der Entwicklungsverlauf. Commit-Nummern in
[log.md](log.md) gehören zum privaten Repo und sind öffentlich nicht aufrufbar.

## System

| Seite | Worum es geht | Stand |
|---|---|---|
| [ablaeufe-und-n8n](pages/system/ablaeufe-und-n8n.md) | Wiederkehrende Läufe, Überfälligkeit, signierte Hooks, Workflows, warum n8n keine Zugangsdaten hält, Telegram nur ausgehend | zu prüfen · 2026-12-23 |
| [architektur](pages/system/architektur.md) | Module, Weg einer Anfrage, echte und Demo-Daten, Konfigurationsdateien | stabil · 2026-12-25 |
| [backup-und-wiederherstellung](pages/system/backup-und-wiederherstellung.md) | Verschlüsseltes Backup mit Schlüssel, Wiederherstellung mit Prüfung | stabil · 2026-12-25 |
| [datenbank](pages/system/datenbank.md) | SQLCipher, Migrationen 1–14, Transaktionen, Protokoll nur anhängend | stabil · 2026-12-03 |
| [datenordner-und-geheimnisse](pages/system/datenordner-und-geheimnisse.md) | Datenordner außerhalb von Git, Reihenfolge Umgebung → Datei → Tresor | stabil · 2026-12-25 |
| [demo](pages/system/demo.md) | Erfundene Familie, Kontoauszug, Postfach und Bank ohne Netz | stabil · 2026-12-25 |
| [server](pages/system/server.md) | Umzug auf einen Linux-Server: LUKS-Volume, systemd-creds, nur Tailscale, Ausrollen ohne Remote | zu prüfen · 2026-12-25 |
| [sicherheit-und-zugang](pages/system/sicherheit-und-zugang.md) | Login, Host- und Origin-Prüfung, Cookies, CSP, Tailscale-Sperre | zu prüfen · 2026-12-03 |
| [tests-und-ci](pages/system/tests-und-ci.md) | Abgeschottete Tests, Wächtertests, CI | stabil · 2026-12-25 |

## Funktionen

| Seite | Worum es geht | Stand |
|---|---|---|
| [bank-fints](pages/funktionen/bank-fints.md) | Kontostände und Umsätze per FinTS, TAN-Freigabe in der App, nur lesend | zu prüfen · 2026-12-25 |
| [buecher](pages/funktionen/buecher.md) | Einnahmen und Ausgaben aus bestätigten Quellen, Vorsteuer-Regeln, Zahltag der Belege | stabil · 2026-12-24 |
| [csv-import](pages/funktionen/csv-import.md) | Spaltenprofil je Konto, Dublettenregel (gemeinsam mit der Bank) | Entwurf · 2026-12-25 |
| [eingang-und-karten](pages/funktionen/eingang-und-karten.md) | Fotos, Scans, PDFs, Notizen; Regeln und KI-Stufen; Karten | stabil · 2026-12-25 |
| [fristen-und-kalender](pages/funktionen/fristen-und-kalender.md) | Fristenkatalog, Feiertage, Aufgaben, Termine, Kalender-Abo | zu prüfen · 2026-12-15 |
| [goldset-und-messung](pages/funktionen/goldset-und-messung.md) | 30 erfundene Dokumente, Sperre, Orakel/Replay/Aufnahme | zu prüfen · 2026-12-25 |
| [jahreserklaerungen](pages/funktionen/jahreserklaerungen.md) | Arbeitsblätter USt-Jahreserklärung, Anlage V, Feststellung; Angaben, Verteilung, Einkünfte je Person, mail-to-ledger, Exportpaket | Entwurf · 2026-12-02 |
| [ki-stufen-und-kosten](pages/funktionen/ki-stufen-und-kosten.md) | Modelle je Stufe, keine Werkzeuge, Budget, Cache, Freigabe F7 | zu prüfen · 2026-12-25 |
| [mail-eingang](pages/funktionen/mail-eingang.md) | IMAP nur lesend, Absender zulassen oder ignorieren | stabil · 2026-12-25 |
| [markt](pages/funktionen/markt.md) | Marktwerte nur aus erlaubten Quellen, eigene Miete gegen Spanne, Verläufe, Lieferung des Prüflaufs | Entwurf · 2026-12-03 |
| [mietkontrolle](pages/funktionen/mietkontrolle.md) | Soll und Ist je Vertrag und Monat, Vorschlagsregeln, Ja/Nein-Abfrage | zu prüfen · 2026-12-25 |
| [stammdaten](pages/funktionen/stammdaten.md) | Rechtsträger, Objekte, Einheiten, Beteiligungen, Prüfliste | Entwurf · 2026-12-02 |
| [ueberblick-und-frage](pages/funktionen/ueberblick-und-frage.md) | Kennzahlen je Objekt (Rendite, Instandhaltung, Laufzeiten), Wertansätze, Maßnahmen, Personen nebeneinander; Frag Claude mit lesenden Werkzeugen und Zahlenprüfung | Entwurf · 2026-12-25 |
| [ustva](pages/funktionen/ustva.md) | Voranmeldungs-Entwurf mit Herleitung, Bestätigen, Blatt, Berichtigung | zu prüfen · 2026-12-25 |
| [vertraege-und-lease-desk](pages/funktionen/vertraege-und-lease-desk.md) | Verträge mit datierten Bedingungen, lease-desk nur lesend | Entwurf · 2026-12-23 |

## Referenz

| Seite | Worum es geht | Stand |
|---|---|---|
| [befehle](pages/referenz/befehle.md) | Alle Befehle der Kommandozeile und das Startskript | stabil · 2026-12-25 |
| [checkliste-neue-funktion](pages/referenz/checkliste-neue-funktion.md) | Was jede neue Funktion braucht | Entwurf · 2026-12-25 |
| [externe-quellen](pages/referenz/externe-quellen.md) | Jede externe Quelle mit Lesedatum | stabil · 2026-12-25 |
| [grundregeln](pages/referenz/grundregeln.md) | Die neun Grundregeln und wo sie im Code und in Tests durchgesetzt sind | zu prüfen · 2026-12-25 |
