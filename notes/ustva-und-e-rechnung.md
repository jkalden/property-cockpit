# UStVA-Vordruck und E-Rechnung: Quellen (gelesen am 02.12.2026)

Kennzeichnung: [B] Primärquelle gelesen, [S] Sekundärquelle, [U] unklar. Keine Steuerberatung; das ist die Grundlage,
auf der das Cockpit vorbereitet.

## UStVA-Vordruck 2026 (Grundlage von `cockpit/config/ustva.yaml`)

- BMF-Schreiben vom 29.12.2025, Vordruckmuster USt 1 A, USt 1 H, USt 1 E für 2026 [B]:
  https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/2025-12-29-vordruckmuster-USt-voranmeldung-2026.pdf
  (Geschäftszeichen nur aus Sekundärquelle [S]).
- Verwendete Kennzahlen [B]: 81 (19 %), 86 (7 %), 48 (steuerfreie Umsätze ohne Vorsteuerabzug, die Anleitung nennt
  Grundstücksvermietung nach § 4 Nr. 12), 66 (Vorsteuer aus Rechnungen), 39 (Abzug der Sondervorauszahlung, in der
  Regel Dezember), 83 (verbleibende Vorauszahlung bzw. Überschuss), 10 (berichtigte Anmeldung).
- Rundung [B]: Bemessungsgrundlagen „in vollen Euro (ohne Centbeträge)“ (USt 1 E 2026, Zeilen 13–16); Steuer in Euro
  und Cent. Dass zugunsten des Unternehmers abgerundet werden darf, steht nur in Sekundärquellen [S].
- Vordruck 2027: am 02.12.2026 nicht gefunden. Deshalb kein Katalog für 2027.

## XML-Upload in Mein ELSTER

- Hilfe zum UStVA-Upload [B]: https://www.elster.de/eportal/helpGlobal?themaGlobal=ustva_upload
- Die Schnittstellenbeschreibung liegt im ERiC-Dokumentationspaket im Entwicklerbereich; Zugang nach Registrierung
  als Hersteller [B]: https://www.elster.de/eportal/infoseite/entwickler
- Folge: Das Cockpit baut keinen XML-Export, solange die Beschreibung nicht vorliegt (das Format wird nicht geraten).

## E-Rechnung (Prüfpunkt E-Rechnung)

Quellen:
- BMF-Schreiben vom 15.10.2025 (BStBl I S. 1806) [B]:
  https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2025-10-15-einfuehrung-obligatorische-e-rechnung.pdf
- BMF-Schreiben vom 15.10.2026, ergänzende Regelungen [B]:
  https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2026-10-15-obligatorische-elektronische-rechnung.pdf
- § 14, § 19, § 27 UStG [B]: https://www.gesetze-im-internet.de/ustg_1980/
- FAQ des BMF zur E-Rechnung (Stand laut Seite 30.11.2026) [B]:
  https://www.bundesfinanzministerium.de/Content/DE/FAQ/e-rechnung.html

Ergebnis:
- Empfang: Seit 01.01.2025 muss jeder inländische Unternehmer E-Rechnungen empfangen können, auch wer nur steuerfrei
  vermietet; ein Mailpostfach genügt [B].
- Ausstellung: Pflicht bei Leistungen an inländische Unternehmer, nicht bei steuerfreien Umsätzen nach § 4 Nr. 8–29
  (also nicht bei steuerfreier Vermietung) [B]. Gewerbemiete mit Option an Unternehmer: Pflicht [B].
- Übergang (§ 27 Abs. 38 UStG) [B]: Umsätze bis 31.12.2026 auch auf Papier oder (mit Zustimmung) in anderem
  elektronischem Format; 2027 nur noch bei einem Gesamtumsatz des Vorjahres bis 800.000 € (steuerfreie Mieten zählen
  nach § 19 Abs. 2 nicht mit) oder per EDI; ab 2028 keine Übergangsregel.
- Mietverträge als Dauerrechnung [B]: Bei Pflicht genügt eine E-Rechnung für den ersten Zeitraum mit dem Vertrag als
  Anhang oder klarem Bezug. Bestehende Dauerrechnungen brauchen keine zusätzliche E-Rechnung, solange sich die
  Rechnungsangaben nicht ändern; bei einer Änderung (z. B. Mieterhöhung) ist eine neue E-Rechnung nötig.
- Formate [B]: nach EN 16931 (XRechnung, ZUGFeRD ab 2.0.1, nicht die Profile MINIMUM und BASIC-WL).
- Vorsteuer [B]: Ist für den Lieferanten eine E-Rechnung Pflicht und stellt er eine sonstige Rechnung aus, berechtigt
  diese dem Grunde nach nicht zum Vorsteuerabzug (Abschn. 15.2a UStAE i. d. F. des Schreibens vom 15.10.2025).
  Folge für das Cockpit ab 2027/2028: offener Punkt im Backlog (Format eingehender Rechnungen erkennen).
