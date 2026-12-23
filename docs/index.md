# Index

Katalog aller Seiten unter `pages/`, nach Ordner, darin alphabetisch. Zuerst hier nachsehen, dann in die Seiten,
erst dann in den Code. Regeln: [CLAUDE.md](CLAUDE.md) · Verlauf: [log.md](log.md) · Offenes: [backlog.md](backlog.md)

## System

| Seite | Worum es geht | Stand |
|---|---|---|
| [[ablaeufe-und-n8n]] | Wiederkehrende Läufe, Überfälligkeit, signierte Hooks, Workflows, warum n8n keine Zugangsdaten hält, Telegram nur ausgehend | zu prüfen · 2026-12-23 |
| [[architektur]] | Module, Weg einer Anfrage, echte und Demo-Daten, Konfigurationsdateien | stabil · 2026-12-02 |
| [[backup-und-wiederherstellung]] | Verschlüsseltes Backup mit Schlüssel, Wiederherstellung mit Prüfung | stabil · 2026-12-03 |
| [[datenbank]] | SQLCipher, Migrationen 1–14, Transaktionen, Protokoll nur anhängend | stabil · 2026-12-03 |
| [[datenordner-und-geheimnisse]] | Datenordner außerhalb von Git, Reihenfolge Umgebung → Datei → Tresor | stabil · 2026-12-03 |
| [[demo]] | Erfundene Familie, Kontoauszug, Postfach und Bank ohne Netz | stabil · 2026-12-22 |
| [[server]] | Umzug auf einen Linux-Server: LUKS-Volume, systemd-creds, nur Tailscale, Ausrollen ohne Remote | zu prüfen · 2026-12-03 |
| [[sicherheit-und-zugang]] | Login, Host- und Origin-Prüfung, Cookies, CSP, Tailscale-Sperre | zu prüfen · 2026-12-03 |
| [[tests-und-ci]] | Abgeschottete Tests, Wächtertests, CI | stabil · 2026-12-03 |

## Funktionen

| Seite | Worum es geht | Stand |
|---|---|---|
| [[bank-fints]] | Kontostände und Umsätze per FinTS, TAN-Freigabe in der App, nur lesend | zu prüfen · 2026-12-02 |
| [[buecher]] | Einnahmen und Ausgaben aus bestätigten Quellen, Vorsteuer-Regeln, Zahltag der Belege | stabil · 2026-12-02 |
| [[csv-import]] | Spaltenprofil je Konto, Dublettenregel (gemeinsam mit der Bank) | Entwurf · 2026-12-02 |
| [[eingang-und-karten]] | Fotos, Scans, PDFs, Notizen; Regeln und KI-Stufen; Karten | stabil · 2026-12-22 |
| [[fristen-und-kalender]] | Fristenkatalog, Feiertage, Aufgaben, Termine, Kalender-Abo | zu prüfen · 2026-12-15 |
| [[goldset-und-messung]] | 30 erfundene Dokumente, Sperre, Orakel/Replay/Aufnahme | zu prüfen · 2026-12-22 |
| [[jahreserklaerungen]] | Arbeitsblätter USt-Jahreserklärung, Anlage V, Feststellung; Angaben, Verteilung, Einkünfte je Person, mail-to-ledger, Exportpaket | Entwurf · 2026-12-02 |
| [[ki-stufen-und-kosten]] | Modelle je Stufe, keine Werkzeuge, Budget, Cache, Freigabe F7 | zu prüfen · 2026-12-22 |
| [[mail-eingang]] | IMAP nur lesend, Absender zulassen oder ignorieren | stabil · 2026-12-02 |
| [[markt]] | Marktwerte nur aus erlaubten Quellen, eigene Miete gegen Spanne, Verläufe, Lieferung des Prüflaufs | Entwurf · 2026-12-03 |
| [[mietkontrolle]] | Soll und Ist je Vertrag und Monat, Vorschlagsregeln, Ja/Nein-Abfrage | zu prüfen · 2026-12-02 |
| [[stammdaten]] | Rechtsträger, Objekte, Einheiten, Beteiligungen, Prüfliste | Entwurf · 2026-12-02 |
| [[ueberblick-und-frage]] | Kennzahlen je Objekt (Rendite, Instandhaltung, Laufzeiten), Wertansätze, Maßnahmen, Personen nebeneinander; Frag Claude mit lesenden Werkzeugen und Zahlenprüfung | Entwurf · 2026-12-03 |
| [[ustva]] | Voranmeldungs-Entwurf mit Herleitung, Bestätigen, Blatt, Berichtigung | zu prüfen · 2026-12-02 |
| [[vertraege-und-lease-desk]] | Verträge mit datierten Bedingungen, lease-desk nur lesend | Entwurf · 2026-12-02 |

## Referenz

| Seite | Worum es geht | Stand |
|---|---|---|
| [[befehle]] | Alle Befehle der Kommandozeile und das Startskript | stabil · 2026-12-22 |
| [[checkliste-neue-funktion]] | Was jede neue Funktion braucht | Entwurf · 2026-12-02 |
| [[externe-quellen]] | Jede externe Quelle mit Lesedatum | stabil · 2026-12-15 |
| [[grundregeln]] | Die neun Grundregeln und wo sie im Code und in Tests durchgesetzt sind | zu prüfen · 2026-12-03 |
