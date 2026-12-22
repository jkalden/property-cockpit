#!/usr/bin/env bash
# Base setup of the cockpit server (milestone 13). Debian 13 (trixie), run as root, step by step:
#
#   bash einrichten.sh basis       packages, user "cockpit", folders, automatic security updates, Tailscale package
#   (then the OWNER logs the server into the tailnet himself:  tailscale up --ssh)
#   bash einrichten.sh firewall    only Tailscale gets in: ufw denies all inbound except on tailscale0
#   bash einrichten.sh python      Python 3.14 through uv into /opt/cockpit/python (Debian 13 ships 3.13)
#
# Sources (read 2026-12-03, notes/server.md): Tailscale apt repository and "secure a server" guide
# (tailscale.com/kb/1031, /kb/1077, pkgs.tailscale.com/stable), Tailscale needs no inbound port (/kb/1082).
# Before the first run: go through it line by line; it was written without a server to test on.
# Docker for n8n: install it as docs.docker.com/engine/install/debian describes; volume.sh entsperren starts n8n
# with deploy/n8n/docker-compose.server.yml once /srv/cockpit/n8n.env exists on the encrypted volume.
set -euo pipefail

need_root() { [ "$(id -u)" -eq 0 ] || { echo "als root ausführen"; exit 1; }; }

basis() {
  need_root
  . /etc/os-release
  [ "${VERSION_CODENAME:-}" = "trixie" ] || { echo "erwartet Debian 13 (trixie), gefunden: ${PRETTY_NAME:-?}"; exit 1; }
  apt-get update
  apt-get install -y --no-install-recommends ufw cryptsetup unattended-upgrades curl ca-certificates git
  dpkg-reconfigure -f noninteractive unattended-upgrades
  id cockpit >/dev/null 2>&1 || useradd --system --home-dir /opt/cockpit --shell /usr/sbin/nologin cockpit
  install -d -o root -g root -m 0755 /opt/cockpit /opt/cockpit/releases
  install -d -o root -g cockpit -m 0750 /etc/cockpit
  install -d -m 0700 /srv/cockpit
  # Tailscale from its own apt repository (kb/1031, Debian trixie)
  curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
  curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
  apt-get update
  apt-get install -y tailscale
  echo "Weiter: du meldest den Server selbst im Tailnet an:  tailscale up --ssh"
  echo "Danach:  bash einrichten.sh firewall"
}

firewall() {
  need_root
  tailscale status >/dev/null 2>&1 || { echo "Tailscale ist noch nicht angemeldet (tailscale up --ssh)"; exit 1; }
  ip link show tailscale0 >/dev/null 2>&1 || { echo "Schnittstelle tailscale0 fehlt"; exit 1; }
  # kb/1077: deny incoming, allow outgoing, allow in on tailscale0; ssh only through the tailnet afterwards.
  ufw default deny incoming
  ufw default allow outgoing
  ufw allow in on tailscale0
  ufw --force enable
  ufw status verbose
  echo "Ab jetzt nur noch über Tailscale erreichbar. Die Firewall des Anbieters zusätzlich: alles eingehend sperren."
  echo "Zur Sicherheit offen lassen: die Konsole des Anbieters, falls du dich aussperrst."
}

python() {
  need_root
  command -v uv >/dev/null 2>&1 || { echo "uv fehlt: docs.astral.sh/uv/getting-started/installation (systemweit installieren)"; exit 1; }
  # outside /root, so the service user can run it (the unit has ProtectHome=yes)
  export UV_PYTHON_INSTALL_DIR=/opt/cockpit/python
  uv python install 3.14
  echo "Python 3.14 liegt unter /opt/cockpit/python. Die App installiert ausrollen.ps1 vom Desktop aus."
}

case "${1:-}" in
  basis) basis ;;
  firewall) firewall ;;
  python) python ;;
  *) echo "Aufruf: bash einrichten.sh basis|firewall|python"; exit 2 ;;
esac
