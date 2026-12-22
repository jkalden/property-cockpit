# Marktdaten und n8n: Quellen (gelesen am 03.12.2026)

Recherche für Meilenstein 12 nach Grundregel 9. Gelesen von zwei Hilfsagenten und von mir, wo angegeben.

## Destatis GENESIS-Online

- Handbuch „User Guide Web Services“, Version 5.1 vom 01.06.2026:
  https://genesis.destatis.de/datenbank/online/docs/GENESIS-Webservices_Introduction.pdf
- Basis `https://genesis.destatis.de/genesisWS/rest/2020/`, nur POST; Zugangsdaten im HTTP-Kopf (`username`,
  `password`), ein persönlicher Token (32 Zeichen) steht statt des Benutzernamens in `username`, ohne Passwort.
  Weitere Parameter im Rumpf als `application/x-www-form-urlencoded`.
- `data/table` liefert die Tabelle als CSV in einer JSON-Antwort (`Object.Content`), `data/tablefile` als Datei
  (CSV-Formate als ZIP). Das CSV ist eine Kreuztabelle, deren Aufbau je Tabelle wechselt; deshalb wird der Parser erst
  an einer echten Antwort gebaut (Format `roh` im Katalog).
- `stand` („dd.mm.yyyy hh:mm“): Tabelle nur, wenn die Daten neuer sind. Antwort endet mit „Stand: …“.
- Tabellen: 61111-0002 Verbraucherpreisindex nach Monaten (2020 = 100; Umstellung auf 2025 voraussichtlich 2028);
  61262-0002 Häuserpreisindex, Quartale, seit 2026 auf 2025 = 100 umbasiert (alte Werte ungültig, einmal ganz neu
  laden). Nettokaltmieten: 61111-0020/-0021 (Länder); die bundesweite Reihe ist nicht verifiziert.
- Lizenz dl-de/by-2-0 (https://www.destatis.de/DE/Service/Impressum/copyright-genesis-online.html); Vorlage
  „Datenquelle: Statistisches Bundesamt (Destatis), Genesis-Online, <Abrufdatum>; Datenlizenz by-2-0“; die Lizenz
  (https://www.govdata.de/dl-de/by-2-0, Ziff. 2) verlangt Bereitsteller, Lizenzhinweis mit Verweis und Datensatz.

## Deutsche Bundesbank

- API: https://statistiken.bundesbank.de/statistiken-de/hilfe-970224?article=bundesbank-sdmx-web-service-api-991208 ;
  `GET https://api.statistiken.bundesbank.de/rest/data/{flow}/{key}?format=sdmx_csv`, kein Schlüssel nötig.
- Reihe BBIM1.M.DE.B.A2C.P.R.A.2250.EUR.N (SUD119), Effektivzins Wohnungsbaukredite, Zinsbindung über 10 Jahre.
  Eine Probe mit `lastNObservations=4` habe ich am 03.12.2026 selbst abgerufen: Kopfzeile mit `BBK_ID`,
  `TIME_PERIOD`, `OBS_VALUE`, `OBS_STATUS`; Trennzeichen „;“, Dezimalpunkt „.“.
- Nutzung: Weiterverwendung kostenlos mit Quellenangabe, Daten unverändert; Daten Dritter ausgenommen
  (https://www.bundesbank.de/de/startseite/benutzerhinweise/nutzungsbedingungen-regelung-fuer-die-weiterverwendung-von-eszb-statistiken-613500).
  Der Wohnimmobilienpreisindikator beruht auf lizenzierten Daten der bulwiengesa AG und ist deshalb nicht im Katalog.

## Transparenzportal Hamburg

- CKAN: `https://suche.transparenz.hamburg.de/api/3/action/package_search`; Mietenspiegel und Bodenrichtwerte unter
  dl-de-by-2.0. Jede Fassung ist ein neues Paket mit Zahlensuffix; aktuell ist das mit `latestVersion: "true"`.
  Vorerst von Hand erfasst.

## Ausgeschlossene Portale (Bedingungen bestätigt)

- ImmobilienScout24, Verbraucher-AGB Stand 17.02.2024, Ziff. 8.2 (keine automatisierte Abfrage) und 8.3 (keine eigene
  Datenbank): https://www.immobilienscout24.de/agb/verbraucher-agb.html
- Kleinanzeigen, Nutzungsbedingungen ab 17.02.2024, § 5 Nr. 1: https://themen.kleinanzeigen.de/nutzungsbedingungen/
- Immowelt: nicht geprüft, gilt als Verbot.

## n8n

- Stabil am 03.12.2026: 3.4.3 (https://github.com/n8n-io/n8n/releases); 3.0 stabil seit 26.11.2026, Upgrade von 2.x nur
  in eine Richtung (https://docs.n8n.io/changelog/v30-breaking-changes).
- Knoten aus dem Quelltext: Schedule Trigger 1.4 (`rule.interval[].field/daysInterval/hoursInterval/triggerAtHour`),
  HTTP Request 4.5 (`options.response.response.responseFormat: text`, `outputPropertyName`, `neverError`,
  `fullResponse`; `authentication: genericCredentialType`, `genericAuthType: httpHeaderAuth`), Crypto 2 (`action`
  hash/hmac, `type: SHA256`, `encoding: hex`; HMAC-Geheimnis nur aus dem Credential `crypto.hmacSecret`), Code 2
  (`mode`, `language`, `jsCode`).
- `$env` ist seit 2.0 standardmäßig gesperrt (https://docs.n8n.io/hosting/configuration/environment-variables/security/);
  Freischalten zeigte allen Workflows alle Variablen des Containers.
- `host.docker.internal` erreicht laut Docker-Doku Dienste auf dem Host; ob auch solche, die nur auf 127.0.0.1
  lauschen, sagt die Doku nicht (https://docs.docker.com/desktop/features/networking/networking-how-tos/).
