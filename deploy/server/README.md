# The cockpit on a server (milestone 13)

From the desktop to a small Linux server in Germany, reachable only through Tailscale. Nothing here is set up yet:
the choice and purchase of the server and the storage of secrets on it are the owner's decisions (PLAN F12).

## What protects what

| Threat | Protection |
|---|---|
| Access from the internet | No open port: the provider's firewall and ufw let nothing in except Tailscale (`einrichten.sh firewall`). The app and n8n listen on 127.0.0.1 only; Tailscale Serve brings HTTPS into the tailnet. Login and the Tailscale login check stay as on the desktop. |
| A copy of the server's disks (provider, snapshot, decommissioned hardware) | Data, backups, n8n's data and every secret file lie on an extra volume encrypted with LUKS2 (`volume.sh`). None of the providers compared in `notes/server.md` promises encryption at rest for VPS disks (read 2026-12-03); the passphrase is typed after every reboot and stored nowhere. |
| Secrets in files, units, environment, logs | `systemd-creds`: each secret is encrypted with the host key; systemd decrypts it only for the running service into a private in-memory directory; the app reads it via `COCKPIT_<NAME>_FILE`. The `.cred` files lie on the LUKS volume, so the host key on the system disk alone opens nothing. |
| root on the running server | Not protected: root can read the unlocked volume and the decrypted credentials (systemd documents this). Hence: SSH only through Tailscale, automatic security updates, nothing else on the server. |

## Setting up (after the owner's choice and purchase)

1. Order the server (Debian 13, x86_64, German location) and an extra volume of about 20 GB; in the provider's
   panel: conclude the data processing agreement, firewall "deny all inbound".
2. As root on the server, via the provider's console the first time:
   `bash einrichten.sh basis`, then **the owner** runs `tailscale up --ssh` (login in the browser), then
   `bash einrichten.sh firewall`. From now on: `ssh root@<server>` through Tailscale only.
3. Install `uv` (docs.astral.sh/uv) and Docker (docs.docker.com/engine/install/debian), then `bash einrichten.sh python`.
4. `bash volume.sh einrichten /dev/disk/by-id/<volume>` (the owner chooses the LUKS passphrase).
5. From the desktop: `powershell -File deploy\server\ausrollen.ps1 -Server <server>`.
6. Settings: `deploy/server/cockpit.env.example` to `/etc/cockpit/cockpit.env`.
7. Move the data (one backup, verified on the way):
   - desktop: `python -m cockpit backup --to <folder>`; copy the file with `scp` over Tailscale;
   - server: `/opt/cockpit/app/.venv/bin/python -m cockpit restore <file> /srv/cockpit/daten --schluessel-an-pipe | systemd-creds encrypt --name=db_key - /srv/cockpit/creds/db_key.cred`
     (the key goes straight from the backup into the encrypted file, never onto the screen); `chown -R cockpit:cockpit /srv/cockpit/daten`;
   - the other secrets: `bash volume.sh geheimnis backup_passphrase`, `… webhook_secret`, later the optional ones;
   - login passphrase: it is part of the data folder (`auth.json`) and moves with it.
8. `bash volume.sh entsperren`; `tailscale serve --bg localhost:8040`; add the server's name to
   `COCKPIT_ALLOWED_HOSTS`.
9. n8n: `deploy/n8n/.env.example` to `/srv/cockpit/n8n.env` with new random values; `volume.sh entsperren` starts it;
   editor through `ssh -L 5690:127.0.0.1:5678 root@<server>`; workflows from `deploy/n8n/workflows-server/`.

## Checks before the desktop is switched off (PLAN M13)

- The desktop backup restored on the server: `restore` reports integrity ok and the same number of log entries.
- A port scan from outside finds nothing open (e.g. from a phone outside the tailnet).
- The approval in the banking app works from the phone.
- Both machines run side by side for a week; then the desktop's runs are switched off.

## Still to verify on the server (written without one)

- Every line of `einrichten.sh` and `volume.sh`; `UV_PYTHON_INSTALL_DIR` and `uv venv --python 3.14` as used.
- `ExecStartPre` sees the credentials like `ExecStart`; `%d` in `Environment=` resolves to the credentials directory.
- The n8n container's user id (1000 assumed) for `/srv/cockpit/n8n`.
- A second copy of the backups outside the server (PLAN F4): owner's decision, e.g. the desktop fetches them daily.

Sources: `notes/server.md`.
