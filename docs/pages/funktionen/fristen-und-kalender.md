---
title: Fristen und Kalender
type: funktion
status: zu-pruefen
updated: 2026-12-15
code: [cockpit/fristen.py, cockpit/config/fristen.yaml, cockpit/feiertage.py, cockpit/web_fristen.py, cockpit/jobs.py, cockpit/templates/kalender.html, tests/test_fristen.py]
quellen: [notes/minijob.md]
---

# Fristen und Kalender

Fristen, Aufgaben und Termine stehen in einem Kalender. Diese Seite fasst sie zusammen, weil der Kalender alle drei
gemeinsam zeigt und exportiert. Steuer- und Vertragsfristen berechnet der Code aus den Stammdaten und einem festen
Regelkatalog, nie ein Modell. Gespeichert wird nur, was der Eigentümer zu einer Frist entschieden hat.

## Zweck

Der Eigentümer sieht jede Frist mit Rechtsquelle, Empfehlung und, bei der UStVA, einem früheren internen Zieltermin.
Was vor dem Start der Verfolgung lag, wird nicht als überfällig gemeldet. Der Kalender lässt sich als ICS-Datei laden
oder per geheimer Adresse abonnieren.

## Ablauf

- **/kalender** zeigt die nächsten 60 Tage (wählbar 7 bis 400), gruppiert nach Monat, davor eine Gruppe „Überfällig“.
  Mit dem Haken „auch Fristen vor dem …“ (`vorher=1`) erscheint die Gruppe „Vor Beginn der Verfolgung“.
- Je Frist (nicht bei Info-Einträgen): **Erledigt**, **verlängern** (Datum und Grund), **entfällt** (Grund),
  bei erledigten oder entfallenen **wieder öffnen** (`POST /fristen/aktion`).
- **/aufgaben**: offene Aufgaben, die letzten 20 erledigten oder verworfenen, Formular für eine neue Aufgabe, Knopf
  „erledigt“ (`POST /aufgabe/<id>/erledigt`). Termine entstehen über `/neu/termin` (allgemeines Formular, siehe
  [stammdaten](stammdaten.md)) oder aus einer angenommenen Eingangskarte (`cockpit/karten.py`).
- Startseite: offene Einträge der nächsten 14 Tage (`cockpit/app.py`).
- **/betrieb**: „Fristen verfolgen ab“ (Datum), Zieltag der UStVA (1 bis 9), neue Abo-Adresse, Knopf für den Ablauf
  „Fristen neu berechnen“.

## Regeln im Code

**Katalog** (`cockpit/config/fristen.yaml`, gelesen von `fristen.katalog()`): je Fristart Rechtsquelle und eine von Hand
geschriebene Empfehlung. Berechnet in `fristen.berechnen()` in cockpit/fristen.py:

| Regel | Wann | Datum | Schlüssel |
|---|---|---|---|
| `ustva` | Steuerkonto mit USt und Zeitraum `monat` oder `quartal` | 10. des Folgemonats nach Zeitraumende; mit `dauerfrist = ja` einen Monat später | `ustva:<steuerkonto>:<JJJJ-MM>` |
| `sondervorauszahlung` | monatlich und `dauerfrist = ja` | 10. Februar | `svz:<steuerkonto>:<Jahr>` |
| `jahreserklaerung` | je erkannter Steuerart (USt, KSt, GewSt, Feststellung, ESt) | 31. Juli des Folgejahres | `jahr:<steuerkonto>:<art>:<Jahr>` |
| `minijob_nachweis`, `minijob_zahlung` | Steuerkonto mit „Minijob“ in den Steuerarten | Beitragsnachweis am Tag vor dem fünftletzten, Zahlung am drittletzten Bankarbeitstag des Monats (Bankarbeitstage der Minijob-Zentrale: ohne NRW-Feiertage, 24.12. und 31.12.) | `minijob:<steuerkonto>:<JJJJ-MM>:nachweis` bzw. `:zahlung` |
| `minijob_jahresmeldung` | wie oben | 15. Februar (Jahresmeldung), 16. Februar (UV-Jahresmeldung), **ohne** Verschiebung | `minijob:<steuerkonto>:<Jahr>:jahr` bzw. `:uv` |
| `offenlegung` | jeder Rechtsträger mit `art = gmbh` | 31. Dezember des Folgejahres, **ohne** Verschiebung | `offenlegung:<rt>:<Jahr>` |
| `vertragsende` | Vertrag mit `ende` | das Ende (nur Info) | `vertragsende:<vertrag>` |
| `mietstufe` | Vertragsbedingung mit `gueltig_ab` ungleich Vertragsbeginn | `gueltig_ab` (nur Info) | `mietstufe:<bedingung>` |

- **Steuerarten** liest `fristen.steuerarten()` aus dem Freitext `steuerkonto.steuerarten` (Komma, Semikolon oder
  Schrägstrich; unbekannte Wörter fallen weg). Beispiel: GBR-HK mit „USt, Feststellung“, monatlich, Dauerfrist ja:
  UStVA 11/2026 gesetzlich am 10.01.2027 (Sonntag), angezeigt am 11.01.2027.
- **Verschiebung** (§ 108 Abs. 3 AO): `feiertage.naechster_werktag()` schiebt Samstag, Sonntag und Feiertage auf den
  nächsten Werktag. Feiertage aus `feiertage.feiertage()`: bundesweite (Ostern nach Meeus/Jones/Butcher) und für
  `land` HH, NI, SH ab 2018 der Reformationstag. Mit `land = unklar` nur bundesweite, die Frist sagt es dazu.
- **Interner Zieltermin** nur bei der UStVA: Zieltag (Einstellung `ustva_zieltag`, Vorgabe 3) im Fälligkeitsmonat,
  bei Nicht-Werktag rückwärts auf den vorigen Werktag (`feiertage.voriger_werktag()`); nur gesetzt, wenn er vor der
  Frist liegt. Im Beispiel oben: 31.12.2026.
- **Entscheidungen** (`fristen.setzen()`): Status `offen`, `erledigt`, `entfallen`. Verlängern braucht einen Grund,
  „entfällt“ ebenso. Eine Verlängerung ersetzt das Datum (`verschoben_auf`), der Zieltermin entfällt, wenn er nicht
  mehr davor liegt. Jede Änderung geht ins `protokoll`.
- **verfolgt_ab** (`fristen.verfolgt_ab()`): Einstellung `fristen_ab`, sonst der Tag von `init_data` im Protokoll,
  sonst heute. Fristen mit gesetzlichem Datum davor zeigt `fristen.kalender()` nur mit `vor_start` oder wenn sie
  verlängert wurden; sie sind nie „überfällig“.
- **Kalender** (`fristen.kalender()`): Fristen im Zeitraum plus offene überfällige Fristen (Rückblick bis 400 Tage),
  Termine im Zeitraum, offene Aufgaben mit Fälligkeit im Zeitraum oder überfällig. Sortiert nach Datum, dann Frist,
  Aufgabe, Termin, Info.
- **Hinweise** für die Prüfliste (`fristen.hinweise()`): Steuerarten unklar, USt-Zeitraum unklar, Land unklar (Info).
- **Minijob** (Quellen in `notes/minijob.md`): angenommen ist die Pauschsteuer von 2 % über
  die Minijob-Zentrale, deshalb keine Lohnsteuer-Anmeldung; die Frist sagt das im Hinweis. Die Termine 2026 und 2027
  prüft ein Test gegen die amtliche Tabelle der Minijob-Zentrale.
- **Nicht berechnet** (Docstring cockpit/fristen.py): Lohnsteuer-Anmeldungen, Kapitalertragsteuer, Grundsteuer-Raten, Kündigungs-
  und Optionsfristen aus Mietverträgen (bleiben bei lease-desk, siehe [vertraege-und-lease-desk](vertraege-und-lease-desk.md)), die längere Frist
  mit Steuerberater.
- **Ablauf „fristen“** (`cockpit/jobs.py`, alle 24 h, über den signierten n8n-Hook oder Knopf): zählt nur die offenen
  Einträge der nächsten 14 Tage und die überfälligen; er speichert keine Fristen.

**ICS**

- `fristen.ics()`: ganztägige Ereignisse nur mit Titel; als Beschreibung höchstens der interne Zieltermin. Keine
  Beträge, keine Notizen. UID ist der Fristschlüssel. Zeitraum: heute minus 30 bis plus 400 Tage
  (`web_fristen.ICS_TAGE`), ohne Fristen vor der Verfolgung.
- `/kalender.ics` lädt die Datei mit Anmeldung.
- `/kalender/abo/<token>.ics` braucht keine Sitzung. Das Token erzeugt `POST /betrieb/kalender-abo` mit
  `secrets.token_urlsafe(32)`. Es wird einmal auf „Betrieb“ angezeigt, gespeichert wird nur sein SHA-256 (Einstellung
  `kalender_token_hash`). Vergleich mit `secrets.compare_digest`, falsches Token ergibt 404. Eine neue Adresse macht die
  alte ungültig. `cockpit/app.py` lässt auf diesem Pfad nur GET und HEAD zu. Host-Prüfung und, falls eingerichtet,
  Tailscale-Login-Prüfung gelten auch hier.

## Daten

- `frist_status` (schluessel, status, verschoben_auf, grund, erledigt_am, updated_at): nur Entscheidungen. Die
  Fristen selbst werden nicht gespeichert, eine Stammdatenänderung wirkt sofort.
- `aufgabe` (titel, faellig_am, beschreibung, status `offen|erledigt|verworfen`, erledigt_am, Bezüge), `termin` (titel,
  datum, uhrzeit, ort, notiz).
- `settings`: `fristen_ab`, `ustva_zieltag`, `kalender_token_hash`. `steuerkonto.land` (HH, NI, SH, unklar).
- `job_lauf` für den Ablauf, `protokoll` für jede Entscheidung und Einstellung.

## Grenzen und offene Punkte

Siehe [backlog](../../backlog.md).

- Offenlegung: ohne Wochenend-Verschiebung angezeigt. Ob § 108 Abs. 3 AO oder § 193 BGB gilt, ist laut Katalog
  **nicht geprüft**.
- Die Rechtsquellen im Katalog sind in diesem Doku-Lauf **nicht** am Gesetzestext geprüft, nur am Code.
- `fristen.setzen()` prüft weder, ob der Schlüssel zu einer berechneten Frist gehört, noch ob `verschoben_auf` nach dem
  gesetzlichen Datum liegt. Eine einmal eingetragene Verlängerung lässt sich nur überschreiben, nicht löschen.
- Aufgabe „erledigt“ über das allgemeine Bearbeitungsformular `/e/aufgabe/<id>` setzt kein `erledigt_am`; nur der
  Knopf auf /aufgaben tut das, und zwar in einer zweiten Transaktion.
- Überfällige Fristen werden nur bis 400 Tage vor Zeitraumbeginn gesucht.
- Der Feed enthält Titel mit Kürzeln (z. B. „UStVA 11/2026 · GBR-HK“) und frei getippte Termin- und Aufgabentitel,
  auch solche aus Eingangskarten. Das geht an jeden Kalenderdienst, der das Abo liest.
- Nur die Länder HH, NI, SH; weitere verbietet die Tabelle (CHECK).

## Tests

`tests/test_fristen.py`:

- Ostertermine, Landesfeiertage, Verschiebung (Samstag, Sonntag, Karfreitag, Reformationstag, Land unklar).
- UStVA monatlich mit Dauerfrist, Zieltermin und Sondervorauszahlung; ohne Dauerfrist, quartalsweise.
- Minijob: Beitragsnachweis und Zahlung für alle Monate 2026 und 2027 gegen die amtliche Tabelle, Jahresmeldungen.
- Jahreserklärungen und Offenlegung; Verlängern, Erledigt, „entfällt“ ohne Grund abgelehnt.
- `verfolgt_ab`: keine Überfälligen davor, mit `vor_start` sichtbar; Vertragsende und Mietstufe als Info; Hinweise.
- ICS-Format ohne Eurozeichen, Seiten ohne `<script>`, Aufgabenablauf, Fristaktion über die Seite.
- Abo: falsches Token 404, ohne Sitzung 200, POST 405, neue Adresse sperrt die alte.
- Abläufe und Überfälligkeit, signierter Hook (Zeitstempel, Signatur, Wiederholung, Host-Liste), Zieltag-Einstellung.

## Verwandte Seiten

- [stammdaten](stammdaten.md): Steuerkonten (Steuerarten, Zeitraum, Dauerfrist, Land) als Grundlage, allgemeine Formulare.
- [vertraege-und-lease-desk](vertraege-und-lease-desk.md): Vertragsende und Mietstufen.
- [mietkontrolle](mietkontrolle.md): `mieten_ab` richtet sich ohne eigene Einstellung nach `verfolgt_ab`.
- [bank-fints](bank-fints.md): weiterer Ablauf auf „Betrieb“.
