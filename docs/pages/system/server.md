---
title: Server
type: system
status: zu-pruefen
updated: 2026-12-25
code: [deploy/server/README.md, deploy/server/cockpit.service, deploy/server/cockpit.env.example, deploy/server/einrichten.sh, deploy/server/volume.sh, deploy/server/ausrollen.ps1, deploy/n8n/docker-compose.server.yml, cockpit/backup.py, cockpit/cli.py, tests/test_server_dateien.py, tests/test_backup.py]
quellen: [notes/server.md]
---

# Server

## Zweck

Das Cockpit vom Desktop auf einen kleinen Linux-Server in Deutschland umziehen (Meilenstein 13), erreichbar nur über
Tailscale. Vorbereitet, nicht eingerichtet: Wahl und Kauf des Servers und die Geheimnis-Ablage sind Freigabe F12.

## Aufbau

- Debian 13, Python 3.14 über `uv` unter `/opt/cockpit/python`, je Release ein Ordner unter `/opt/cockpit/releases`
  mit eigener virtueller Umgebung, `/opt/cockpit/app` zeigt auf das aktuelle (`ausrollen.ps1`: `git archive` eines
  Commits über Tailscale-SSH; der Server braucht keinen Zugang zu GitHub).
- Zusatz-Volume mit LUKS2 unter `/srv/cockpit`: `daten/` (Datenordner), `backup/`, `creds/` (Geheimnisse),
  `n8n/` und `n8n.env`. Nach jedem Neustart entsperrt der Eigentümer es mit `volume.sh entsperren`; erst dann
  starten App und n8n. Kein Schlüssel liegt auf dem Server.
- Dienst `cockpit.service`: lauscht auf 127.0.0.1:8040, Geheimnisse über `LoadCredentialEncrypted=` aus `creds/`,
  `COCKPIT_KEYRING=0`, Einstellungen aus `/etc/cockpit/cockpit.env`, Härtung (`ProtectSystem=strict`, nur
  `/srv/cockpit` beschreibbar), `cockpit check` vor dem Start. Nicht beim Booten aktiviert.
- Netz: Firewall des Anbieters und ufw lassen nur `tailscale0` herein; Tailscale braucht keinen eingehenden Port.
  HTTPS über `tailscale serve`. n8n im Host-Netz, nur auf 127.0.0.1 (`docker-compose.server.yml`,
  Workflows in `deploy/n8n/workflows-server/`).
- Umzug: Backup vom Desktop, `restore --schluessel-an-pipe | systemd-creds encrypt …` auf dem Server
  ([backup-und-wiederherstellung](backup-und-wiederherstellung.md)).

## Regeln im Code

- `backup.restore(key_out=…)` und `restore --schluessel-an-pipe`: der Datenbankschlüssel geht nur in eine Pipe; ein
  Terminal als Ausgabe wird verweigert.
- `volume.sh einrichten` löscht nur ein Gerät ohne Dateisystem und nur nach getipptem „JA“; `geheimnis NAME` nimmt nur
  die Namen aus `secretstore.ENV` und gibt den Wert von `systemd-ask-password` direkt an `systemd-creds encrypt`.
- `ausrollen.ps1` verlangt einen sauberen Arbeitsbaum.

## Grenzen und offene Punkte

- Nichts davon lief auf einem echten Server; die Liste der zu prüfenden Zeilen steht in `deploy/server/README.md`.
- root auf dem laufenden Server kann alles lesen (systemd-creds schützt nur ruhende Dateien).
- Zweite Kopie der Backups außerhalb des Servers (F4): Entscheidung offen.
- lease-desk liest das Cockpit auf dem Server nicht (`COCKPIT_LEASEDESK_DB` nicht gesetzt). Siehe [backlog](../../backlog.md).

## Tests

`tests/test_server_dateien.py`: Unit liest Geheimnisse nur als Credentials vom Volume unter den Namen aus
`secretstore.py`, App auf Loopback, Skripte ohne Geheimnis und mit `set -euo pipefail`, nur Tailscale durch die
Firewall, Ausrollen nur committeter Dateien. `tests/test_backup.py`: Schlüssel in eine Pipe, nie ins Terminal.
`tests/test_n8n_workflows.py`: Server-Variante von n8n auf Loopback.

## Verwandte Seiten

[ablaeufe-und-n8n](ablaeufe-und-n8n.md) · [datenordner-und-geheimnisse](datenordner-und-geheimnisse.md) · [sicherheit-und-zugang](sicherheit-und-zugang.md) · [backup-und-wiederherstellung](backup-und-wiederherstellung.md) · [grundregeln](../referenz/grundregeln.md)
