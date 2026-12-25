---
title: Abläufe und n8n
type: system
status: zu-pruefen
updated: 2026-12-23
code: [cockpit/jobs.py, cockpit/web_fristen.py, cockpit/web_markt.py, cockpit/app.py, cockpit/web.py, cockpit/bank.py, cockpit/templates/betrieb.html, deploy/n8n/docker-compose.yml, deploy/n8n/README.md, deploy/n8n/.env.example, deploy/n8n/workflows_bauen.py, tests/test_fristen.py, tests/test_n8n_workflows.py]
quellen: [notes/marktdaten.md]
---

# Abläufe und n8n

## Zweck

Wiederkehrende Arbeiten („Abläufe“) laufen in der App selbst, mit den Geheimnissen aus dem Tresor. n8n ist nur die Uhr:
es stößt einen Ablauf über einen signierten Aufruf an. Bleibt der Anstoß aus, warnt das Cockpit, und jeder Ablauf
lässt sich von Hand starten.

## Die Abläufe (`jobs.JOBS`)

| Name | Titel | Intervall | tut |
|---|---|---|---|
| `fristen` | Fristen neu berechnen | 24 h | zählt die offenen Fristen der nächsten 14 Tage und die überfälligen; speichert nichts außer dem Lauf |
| `backup` | Verschlüsseltes Backup | 24 h | `backup.create()` nach `COCKPIT_BACKUP_DIR` ([backup-und-wiederherstellung](backup-und-wiederherstellung.md)) |
| `eingang` | Eingang verarbeiten | 6 h | `vorschlag.verarbeiten()` für Dokumente im Status `neu` |
| `mail` | Postfach lesen | 1 h | `mail.abrufen()`, danach Vorschläge für neue Dokumente |
| `bank` | Kontoumsätze abrufen | 12 h | `bank.job()`: jede Bankanmeldung, wartet nie auf eine TAN (`mit_tan=False`) |

`aktiv(con)`: `mail` zählt nur, wenn in `settings` der Schlüssel `mail` steht (Postfach eingerichtet), `bank` nur,
wenn es einen Schlüssel `bank:<name>` gibt. Die anderen drei sind immer aktiv.

## Ausführung und Überfällig-Regel

- `jobs.run(lay, name, ausloeser)` legt erst eine Zeile in `job_lauf` an, führt aus, fängt jede Ausnahme (der Lauf
  scheitert, die App nicht) und trägt Ende, `ok`, Ergebnis oder Fehler nach. Dazu ein Protokolleintrag `ablauf`,
  Akteur `system` bei n8n, sonst `owner`. Auslöser: `n8n`, `knopf`, `test`.
- **Überfällig**, wenn es keinen erfolgreichen Lauf gibt oder der letzte erfolgreiche länger als 1,5 × Intervall
  zurückliegt (`jobs.status()`). `web_fristen.ablauf_hinweise()` meldet das auf der Startseite (`/`) und in der
  Prüfliste (`/pruefliste`) mit Link auf `/betrieb`.
- Von Hand: Knopf „jetzt starten“ auf `/betrieb` (`POST /betrieb/ablauf/<name>`, danach Ergebnis über `?lauf=<id>`),
  `python -m cockpit mail-abruf`, und der Postfach-Knopf im Eingang.

## Seite „Betrieb“ (`web_fristen.py`, `betrieb.html`)

Abschnitte: Sicherheit (Art und Kennung des Datenordners, Verschlüsselung, Tresor-Backend, VPN-Zugriff, letztes
Backup, Tabelle der Geheimnisse nur mit Quelle), Abläufe (Intervall, letzter Lauf, „von n8n zuletzt“, Knopf),
Kalender-Abo, „Fristen verfolgen ab“, „Mieteingänge prüfen ab“, interner UStVA-Zieltag (1–9), die letzten 20
Protokolleinträge. Jede Änderung einer Einstellung schreibt `einstellung` ins Protokoll.

## Hook-Protokoll

```
POST /api/hooks/job/<name>
X-Cockpit-Timestamp: <Unix-Sekunden>
X-Cockpit-Signature: sha256=<Hex-HMAC-SHA256 von "<timestamp>.<name>" mit webhook_secret>
```

`jobs.check_hook()` prüft in dieser Reihenfolge: kein `webhook_secret` → 404; Zeitstempel keine Zahl oder mehr als
300 s neben der Serveruhr → 401; Signatur falsch (Vergleich in konstanter Zeit) → 401; Signatur schon gesehen → 409
(SHA-256 der Signatur in `hook_seen`, Einträge älter als ein Tag werden dabei gelöscht); unbekannter Ablauf → 404.
Danach läuft der Ablauf synchron; Antwort `{"ok", "ergebnis"}` mit 200 oder 500. In der Guard-Middleware ist der Pfad
von Sitzung, Origin und Tailscale-Login ausgenommen, nicht aber von der Host-Prüfung; dafür gibt es
`COCKPIT_WEBHOOK_HOSTS` ([sicherheit-und-zugang](sicherheit-und-zugang.md)).

Dieselbe Prüfung (`jobs.check_signed`) gilt für zwei weitere Hooks:

| Pfad | signiert | tut |
|---|---|---|
| `POST /api/hooks/markt/<reihe>` | `<ts>.markt.<reihe>.<SHA-256 des Rohinhalts>`, Rumpf `{"inhalt": …}` | Lieferung des Markt-Prüflaufs ([markt](../funktionen/markt.md)) |
| `POST /api/hooks/tagesuebersicht` | `<ts>.tagesuebersicht` | liefert `{"text"}` mit Anzahlen, ohne Beträge und Namen (`web_fristen.tagesuebersicht`) |

Signiert wird beim Markt der Hash des Inhalts, nicht die Bytes der Anfrage, damit es nicht darauf ankommt, wie n8n
das JSON drumherum schreibt.

## n8n (`deploy/n8n/`)

- Eigenes Compose-Projekt `cockpit-n8n`: Dienst `n8n` (Version 3.4.3 aus `N8N_VERSION`, SQLite im Volume
  `n8n_data`, Diagnose aus, Zeitzone Europe/Berlin, Port nur `127.0.0.1:5690`) und ein externer Task-Runner.
- **Keine Geheimnisse in der Umgebung**: das Webhook-Geheimnis ist ein n8n-Credential vom Typ Crypto
  (`hmacSecret`), der GENESIS-Token ein Credential Header Auth, das Bot-Token ein Credential Telegram API;
  alle trägt der Eigentümer in n8n ein, verschlüsselt
  mit `N8N_ENCRYPTION_KEY`. `N8N_BLOCK_ENV_ACCESS_IN_NODE` bleibt `true`: Freischalten zeigte jedem Workflow alle
  Variablen des Containers.
- **Workflows** (`deploy/n8n/workflows/`, erzeugt von `workflows_bauen.py`): je Ablauf einer, Markt-Prüflauf (alle
  14 Tage, je Katalogreihe abrufen → Hash → signieren → liefern), Tagesübersicht (täglich 7 Uhr per Telegram),
  Wächter (stündlich `/healthz`; je eine Telegram-Nachricht, wenn die App nicht mehr mit 200 antwortet und wenn sie
  wieder läuft; der Stand wird erst nach dem Senden gemerkt, ein Fehlversuch wird also wiederholt).
  Importiert unveröffentlicht, Credentials wählt der Eigentümer nach dem Import.
- **Telegram nur ausgehend**: Anzahlen und „App antwortet nicht / läuft wieder“, keine Namen, Beträge oder
  Dokumente, weil Bot-Chats nicht Ende-zu-Ende-verschlüsselt sind. Kein Workflow liest Nachrichten an den Bot, er nimmt
  keine Befehle an. Token und Chat-ID trägt der Eigentümer in n8n ein; Anleitung in `deploy/n8n/README.md`.
- **Tagesübersicht und Wächter veröffentlicht am 23.12.2026**: importiert in n8n 3.4.3, signierter Aufruf mit echtem
  Geheimnis und Telegram-Nachricht im Testlauf der Tagesübersicht bestätigt. Fristen und Backup liefen am
  selben Tag aus n8n durch und sind veröffentlicht; die übrigen Workflows fehlen.
- **Gestartet am 03.12.2026** (Freigabe des Eigentümers): n8n 3.4.3 und Runner laufen auf dem Desktop, Editor unter
  `http://127.0.0.1:5690`. Aus dem Container erreicht `http://host.docker.internal:8040` die App, obwohl sie nur auf
  127.0.0.1 lauscht (Docker Desktop); geprüft mit `/healthz` und dem Job-Hook. Konto, Zugangsdaten und Import der
  Workflows macht der Eigentümer.
- **Was n8n mit seinen Geheimnissen kann**: Läufe aus `jobs.JOBS` anstoßen, Marktantworten liefern, die die App gegen
  ihren Katalog prüft, die Tagesübersicht holen (nur Anzahlen), öffentliche Destatis-Tabellen lesen. Bank-PIN,
  IMAP-Passwort, API-Schlüssel und Backup-Passphrase liest nur die App aus ihrem Tresor.

## Grenzen und offene Punkte

Offene Punkte stehen in `docs/backlog.md`.

- **Nicht geprüft:** die übrigen Workflows; die GENESIS-Anfrage mit Token im
  Kopf.
- Hook und Betrieb-Knopf nehmen jeden Namen aus `JOBS` an, auch einen nicht aktiven Ablauf (`mail` ohne Postfach);
  der Lauf scheitert dann und steht als Fehler in `job_lauf`.
- Der Ablauf `fristen` berechnet nichts Bleibendes; Fristen werden ohnehin bei jedem Seitenaufruf neu gerechnet.
- Der Wächter hat noch keinen echten Ausfall gemeldet (nur im Test nachgestellt). n8n läuft auf demselben Rechner wie die App: ist er
  aus, kommt weder Übersicht noch Warnung; Stille heißt nicht, dass alles läuft.

## Tests

`tests/test_fristen.py`: Läufe und Überfällig-Status, Knopf, Hook (Signatur, Zeit, Wiederholung, unbekannter Name),
Hook-Host muss gelistet sein. `tests/test_mail.py` und `tests/test_bank.py`: Mail- bzw. Bank-Lauf zählt nur, wenn
eingerichtet; der geplante Bank-Lauf wartet nie auf eine TAN. `tests/test_markt.py`: Markt- und
Tagesübersicht-Hook. `tests/test_n8n_workflows.py`: Workflow-Dateien aktuell, ohne Geheimnis und `$env`, passend zur
App; Telegram sendet nur den fertigen Text, der Wächter meldet jeden Wechsel einmal (braucht `node`);
Compose-Datei mit gesperrtem `$env`.

## Verwandte Seiten

[sicherheit-und-zugang](sicherheit-und-zugang.md) · [backup-und-wiederherstellung](backup-und-wiederherstellung.md) · [architektur](architektur.md) · [datenbank](datenbank.md) ·
[fristen-und-kalender](../funktionen/fristen-und-kalender.md) · [eingang-und-karten](../funktionen/eingang-und-karten.md) · [bank-fints](../funktionen/bank-fints.md) · [markt](../funktionen/markt.md)
