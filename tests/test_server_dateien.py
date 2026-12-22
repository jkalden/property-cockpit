"""The server files (milestone 13): secrets only as systemd credentials on the encrypted volume, the app on loopback,
no secret in any file, and the names in step with secretstore.py."""
from __future__ import annotations

import re
from pathlib import Path

from cockpit import secretstore

SERVER = Path(__file__).resolve().parents[1] / "deploy" / "server"


def test_the_unit_reads_secrets_only_from_credentials_on_the_volume():
    unit = (SERVER / "cockpit.service").read_text(encoding="utf-8")
    aktiv = [z for z in unit.splitlines() if z and not z.startswith("#")]
    creds = {m.group(1): m.group(2) for z in aktiv + [z.lstrip("#") for z in unit.splitlines()]
             if (m := re.match(r"LoadCredentialEncrypted=(\w+):(\S+)", z))}
    assert creds and all(p == f"/srv/cockpit/creds/{n}.cred" for n, p in creds.items())
    files = {m.group(1): m.group(2) for z in unit.splitlines()
             if (m := re.match(r"#?Environment=(COCKPIT_\w+)_FILE=%d/(\w+)", z))}
    # every credential is handed over under the variable secretstore reads, and nothing else
    assert files == {secretstore.ENV[n]: n for n in creds}
    assert not any(re.match(r"Environment=COCKPIT_\w*(KEY|SECRET|PASSPHRASE|PASSWORD|PIN)=", z) for z in aktiv)
    assert "ExecStart=/opt/cockpit/app/.venv/bin/python -m cockpit serve --port 8040" in aktiv
    assert "--host" not in unit                                     # serve stays on 127.0.0.1
    assert "RequiresMountsFor=/srv/cockpit" in aktiv and "ProtectSystem=strict" in aktiv
    assert "COCKPIT_KEYRING=0" in unit


def test_settings_example_and_scripts_hold_no_secret():
    env = (SERVER / "cockpit.env.example").read_text(encoding="utf-8")
    for z in env.splitlines():
        if z and not z.startswith("#"):
            name = z.split("=", 1)[0]
            assert not re.search(r"(KEY|SECRET|PASSPHRASE|PASSWORD|PIN|TOKEN)$", name), name
    for skript in ("einrichten.sh", "volume.sh"):
        text = (SERVER / skript).read_text(encoding="utf-8")
        assert "set -euo pipefail" in text and "\r\n" not in text
    vol = (SERVER / "volume.sh").read_text(encoding="utf-8")
    assert "systemd-ask-password" in vol and "systemd-creds encrypt" in vol
    assert "luksFormat --type luks2" in vol and 'read -r -p' in vol      # erasing needs a typed JA
    assert "keyfile" not in vol.lower() and "--key-file" not in vol    # the passphrase is never stored
    names = set(re.search(r"case \"\$n\" in ([\w|]+)\)", vol).group(1).split("|"))
    assert names == set(secretstore.ENV)


def test_rollout_sends_only_committed_files_and_the_firewall_lets_only_tailscale_in():
    roll = (SERVER / "ausrollen.ps1").read_text(encoding="utf-8")
    assert "git archive" in roll and "git status --porcelain" in roll and "scp" in roll
    fw = (SERVER / "einrichten.sh").read_text(encoding="utf-8")
    assert "ufw default deny incoming" in fw and "ufw allow in on tailscale0" in fw
    assert not re.search(r"ufw allow (\d+|ssh|OpenSSH)", fw)                  # no public port
