# Server für das Cockpit: Anbieter und Technik (gelesen am 03.12.2026)

Recherche für Meilenstein 13 nach Grundregel 9, von einem Hilfsagenten mit Quellen; Preise „calc“ = mit 19 % USt
selbst umgerechnet. Vor dem Kauf im Bestellformular noch einmal prüfen: Preise und Verfügbarkeit ändern sich.

## Anbieter (Größe etwa 2 vCPU, 4 GB RAM, 40 GB und mehr)

| | netcup VPS 500 G12.5 | Hetzner CPX22 | IONOS VPS M+ |
|---|---|---|---|
| Größe | 2 vCore, 4 GB, 64 GB SSD | 2 vCPU, 4 GB, 80 GB NVMe | 2 vCore, 4 GB, 120 GB NVMe |
| Preis/Monat | 7,03 € brutto bei 24 Monaten + 1,04 € für Nürnberg = 8,07 € brutto; Monatslaufzeit + 2,47 € | 19,99 € netto / 23,79 € brutto (calc), Nürnberg, IPv4 inklusive | 12 € brutto + 10 € Einrichtung |
| Standort Deutschland | Nürnberg (Aufpreis; ohne Wahl AT, DE oder NL) | Nürnberg NBG1 | Auswahl „EU“; Berlin/Frankfurt nicht belegt |
| Laufzeit | 1, 12 oder 24 Monate | stündlich, kein Mindestzeitraum | monatlich kündbar |
| Zusatz-Volume für LUKS | Local Block Storage 0,012 €/GB netto | Volumes (Preis je GB nicht belegt) | nicht belegt |
| Snapshots/Backup | Snapshots inklusive | Snapshots 0,0143 €/GB; Backup 20 % des Preises | Acronis ab 0,06 €/GB |
| AVV | im Kundenpanel (CCP) | im Konto (accounts.hetzner.com) | Teil der AGB seit 19.07.2022 |
| Firewall des Anbieters | ja, kostenlos | ja, kostenlos | ja |
| Konsole/Rescue | VNC und Rescue | VNC und Rescue | KVM-Konsole |
| Haken | Bindung 12–24 Monate | Seite zeigt „derzeit nicht verfügbar“; Preis nach Erhöhung April 2026 | deutscher Standort im Bestellformular prüfen |

Quellen: netcup.com/en/server/vps/vps-500-g12.5-iv-24m-eu, netcup.com/de/server/vps,
netcup.com/en/server/local-block-storage, netcup.com/en/helpcenter/documentation/general/dpa,
hetzner.com/cloud/regular-performance, docs.hetzner.com/cloud/billing/faq, docs.hetzner.com/cloud/firewalls/overview,
docs.hetzner.com/general/others/data-protection, ionos.de/server/vps, ionos.de/hilfe/datenschutz/…/vereinbarung-zur-
auftragsverarbeitung-avv-mit-ionos-abschliessen. Verworfen: OVHcloud (deutscher VPS-Standort nicht belegt), Contabo
(EU-Hub laut Blog in Frankreich).

Kein Anbieter sagt Verschlüsselung der VPS-Platten zu; deshalb eigenes LUKS auf einem Zusatz-Volume.

## systemd-creds

- `systemd-creds encrypt` (ab systemd 250), AES256-GCM; `--name=` bindet den Namen. Ohne TPM2 schützt der Host-
  Schlüssel `/var/lib/systemd/credential.secret`. `LoadCredentialEncrypted=` (ab 247) entschlüsselt beim Start in
  `$CREDENTIALS_DIRECTORY`, lesbar nur für den Dienst-Benutzer und root.
- Schützt gegen Klartext in Dateien, Units, Umgebung und Swap; nicht gegen root auf dem laufenden Rechner und nicht
  gegen ein Abbild, das auch den Host-Schlüssel enthält (deshalb liegen die `.cred`-Dateien auf dem LUKS-Volume).
- Debian 13: systemd 257; Ubuntu 24.04: 255.
- Quellen: freedesktop.org/software/systemd/man/latest/systemd-creds.html, …/systemd.exec.html, systemd.io/CREDENTIALS.

## Tailscale

- apt-Repository `pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg` und `trixie.tailscale-keyring.list`
  (tailscale.com/kb/1031); `tailscale up --ssh` (kb/1193).
- Keine eingehenden Ports nötig, nur ausgehend TCP 443, UDP 41641 als Quellport, UDP 3478 (kb/1082).
- ufw nach kb/1077: `default deny incoming`, `default allow outgoing`, `allow in on tailscale0`.
- Serve: `tailscale serve --bg localhost:PORT`, nur im Tailnet, HTTPS-Zertifikate im Tailnet aktivieren (kb/1312).

## Python und SQLCipher

- Debian 13 hat Python 3.13.5, Ubuntu 24.04 3.12.3; 3.14 über `uv python install 3.14` (docs.astral.sh/uv).
- `sqlcipher3` 0.6.5 hat cp314-Wheels für Linux x86_64 und aarch64 (pypi.org/project/sqlcipher3).
- `keyring` braucht auf einem Server ohne Sitzung D-Bus und Entsperren; `keyrings.alt` gilt als unsicher. Deshalb auf
  dem Server Dateien über `systemd-creds` statt Keyring.

## n8n auf dem Server

- `N8N_LISTEN_ADDRESS` (Vorgabe `::`), `N8N_PORT` 5678, Broker `127.0.0.1:5679`, Runner-URI
  `http://127.0.0.1:5679` (docs.n8n.io, Umgebungsvariablen Deployment und Task Runner). Im Host-Netz werden `ports:`
  ignoriert (docs.docker.com/engine/network/drivers/host). Ob ein nur auf 127.0.0.1 lauschender Dienst über
  `host-gateway` erreichbar ist, sagt die Docker-Doku nicht; deshalb Host-Netz.
