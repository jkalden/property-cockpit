#!/usr/bin/env bash
# The encrypted volume for the cockpit's data, secrets and backups (milestone 13), run as root.
#
#   bash volume.sh einrichten /dev/disk/by-id/<volume>   LUKS2 on the extra volume (ERASES it), ext4, folders
#   bash volume.sh entsperren                          after every reboot: passphrase, mount, start cockpit and n8n
#   bash volume.sh sperren                             stop the services, unmount, close
#   bash volume.sh geheimnis NAME                      type a secret; stored encrypted with systemd-creds on the volume
#
# Why by hand after a reboot: no provider encrypts VPS disks at rest (checked 2026-12-03, notes/server.md), and a key
# file on the same server would undo the encryption. The passphrase is typed over Tailscale SSH (or the provider's
# console); nothing stores it. The system disk holds no data and no secret in readable form.
set -euo pipefail

NAME=cockpit-daten
MNT=/srv/cockpit
need_root() { [ "$(id -u)" -eq 0 ] || { echo "als root ausführen"; exit 1; }; }

einrichten() {
  need_root
  dev="${1:?Gerät angeben, am besten /dev/disk/by-id/...}"
  [ -b "$dev" ] || { echo "$dev ist kein Blockgerät"; exit 1; }
  if blkid "$dev" >/dev/null 2>&1; then
    echo "$dev trägt schon ein Dateisystem oder LUKS. Abbruch, damit nichts überschrieben wird."; exit 1
  fi
  read -r -p "ALLES auf $dev wird gelöscht. Zum Fortfahren JA eintippen: " ok
  [ "$ok" = "JA" ] || { echo "abgebrochen"; exit 1; }
  cryptsetup luksFormat --type luks2 "$dev"
  echo "$dev" > /etc/cockpit/volume-device
  cryptsetup open "$dev" "$NAME"
  mkfs.ext4 -L cockpit "/dev/mapper/$NAME"
  mkdir -p "$MNT"
  mount "/dev/mapper/$NAME" "$MNT"
  install -d -o cockpit -g cockpit -m 0700 "$MNT/daten" "$MNT/backup"
  install -d -o root -g root -m 0700 "$MNT/creds"
  install -d -o 1000 -g 1000 -m 0700 "$MNT/n8n"        # the n8n image runs as user "node" (uid 1000)
  echo "Fertig. Als Nächstes die Geheimnisse:  bash volume.sh geheimnis db_key  (oder der Umzug, siehe README)"
}

entsperren() {
  need_root
  dev="$(cat /etc/cockpit/volume-device)"
  [ -e "/dev/mapper/$NAME" ] || cryptsetup open "$dev" "$NAME"
  mountpoint -q "$MNT" || mount "/dev/mapper/$NAME" "$MNT"
  systemctl start cockpit
  if [ -f "$MNT/n8n.env" ]; then
    docker compose -f /opt/cockpit/app/deploy/n8n/docker-compose.server.yml --env-file "$MNT/n8n.env" up -d
  fi
  systemctl --no-pager status cockpit | head -n 5
}

sperren() {
  need_root
  systemctl stop cockpit || true
  if [ -f "$MNT/n8n.env" ]; then
    docker compose -f /opt/cockpit/app/deploy/n8n/docker-compose.server.yml --env-file "$MNT/n8n.env" down || true
  fi
  mountpoint -q "$MNT" && umount "$MNT"
  [ -e "/dev/mapper/$NAME" ] && cryptsetup close "$NAME"
  echo "gesperrt"
}

geheimnis() {
  need_root
  n="${1:?Name angeben: db_key, backup_passphrase, webhook_secret, anthropic_api_key, imap_password, bank_pin, fints_produkt_id}"
  case "$n" in db_key|backup_passphrase|webhook_secret|anthropic_api_key|imap_password|bank_pin|fints_produkt_id) ;;
    *) echo "unbekannter Name $n"; exit 1 ;; esac
  mountpoint -q "$MNT" || { echo "Volume nicht entsperrt"; exit 1; }
  # the secret goes from the hidden prompt straight into the encrypted file; it is never shown or written in clear
  systemd-ask-password "$n:" | systemd-creds encrypt --name="$n" - "$MNT/creds/$n.cred"
  chmod 0600 "$MNT/creds/$n.cred"
  echo "$MNT/creds/$n.cred geschrieben. In cockpit.service die Zeilen für $n aktivieren, falls auskommentiert."
}

case "${1:-}" in
  einrichten) einrichten "${2:-}" ;;
  entsperren) entsperren ;;
  sperren) sperren ;;
  geheimnis) geheimnis "${2:-}" ;;
  *) echo "Aufruf: bash volume.sh einrichten GERÄT | entsperren | sperren | geheimnis NAME"; exit 2 ;;
esac
