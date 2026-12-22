# Minijob: Termine der Minijob-Zentrale (gelesen am 15.12.2026)

Für einen gewerblichen Minijob (geringfügig entlohnte Beschäftigung, kein Haushaltsscheck). Recherche nach
Grundregel 9 durch einen Hilfsagenten; die Termine 2026 und 2027 prüft `tests/test_fristen.py` gegen die amtliche
Tabelle.

- **Zahlung:** § 23 Abs. 1 Satz 2 SGB IV, spätestens am drittletzten Bankarbeitstag des Monats, in dem die
  Beschäftigung ausgeübt wird (https://www.gesetze-im-internet.de/sgb_4/__23.html). Die Pauschsteuer von 2 % gilt
  wie die Beiträge (§ 40a Abs. 6 EStG, https://www.gesetze-im-internet.de/estg/__40a.html); Beiträge, Umlagen U1/U2,
  Insolvenzgeldumlage und Pauschsteuer sind ein Gesamtbetrag. Maßgebend ist der Eingang auf dem Konto.
- **Beitragsnachweis:** § 28f Abs. 3 Satz 1 SGB IV, zwei Arbeitstage vor Fälligkeit
  (https://www.gesetze-im-internet.de/sgb_4/__28f.html). Die Minijob-Zentrale nennt dafür den Tag vor dem
  fünftletzten Bankarbeitstag bis 24 Uhr; die AOK nennt denselben Zeitpunkt als fünftletzten Bankarbeitstag 0 Uhr.
  Das Cockpit zeigt die Fassung der Minijob-Zentrale.
- **Bankarbeitstage:** ohne Wochenende, Feiertage am Sitz der Einzugsstelle (für die Minijob-Zentrale NRW, also auch
  Fronleichnam und Allerheiligen), und nie am 24.12. und 31.12.
- **Amtliche Tabelle:** https://www.minijob-zentrale.de/DE/service/online-services/faelligkeitstermine/faelligkeitstermine_node.html
  und https://magazin.minijob-zentrale.de/faelligkeiten-2027-wichtige-termine-fuer-minijob-arbeitgeber/ ; die AOK
  hat dieselben Zahltage (https://www.aok.de/fk/tools/weitere-inhalte/beitraege-und-rechengroessen-der-sozialversicherung/faelligkeit-der-sozialversicherungsbeitraege/werte-2027/).
- **Jährlich:** Jahresmeldung bis 15.02. (§ 10 DEÜV, https://www.gesetze-im-internet.de/de_v/__10.html),
  UV-Jahresmeldung bis 16.02. (§ 28a Abs. 2a SGB IV, https://www.gesetze-im-internet.de/sgb_4/__28a.html).
- **Lohnsteuer:** Mit der Pauschsteuer von 2 % über die Minijob-Zentrale folgt aus § 40a Abs. 6 EStG keine eigene
  Lohnsteuer-Anmeldung (Lesart, nicht wörtlich belegt). Bei 20 % pauschal oder individueller Lohnsteuer:
  Lohnsteuer-Anmeldung zum 10. nach dem Anmeldungszeitraum (§ 41a EStG).

Nicht geprüft: ob § 26 SGB X die Februar-Meldungen bei Wochenende verschiebt; eine gesetzliche Definition von
„Bankarbeitstag“.
