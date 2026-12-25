<#
Rolls the committed state of this repository out to the cockpit server (milestone 13), over Tailscale SSH.

The server needs no access to a remote repository: the code travels as `git archive` of a commit, so only committed files
go, never PLAN.md, .env files or anything git-ignored. On the server each release gets its own folder and virtual
environment; /opt/cockpit/app points to the current one, so the previous release stays for a quick switch back.

  powershell -ExecutionPolicy Bypass -File deploy\server\ausrollen.ps1 -Server cockpit-server [-Commit HEAD]

Needs: Tailscale SSH to root on the server (tailscale up --ssh), uv and Python 3.14 there (einrichten.sh python).
#>
param(
    [Parameter(Mandatory = $true)][string]$Server,
    [string]$Commit = "HEAD"
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Push-Location $repo
try {
    if (git status --porcelain) { Write-Host "Arbeitsbaum nicht sauber: erst committen."; exit 2 }
    $hash = (git rev-parse --short=12 $Commit).Trim()
    $tmp = Join-Path $env:TEMP "cockpit-$hash.tar.gz"
    git archive --format=tar.gz -o $tmp $Commit
    scp $tmp "root@${Server}:/tmp/cockpit-$hash.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw "scp fehlgeschlagen" }
    $remote = @"
set -euo pipefail
rel=/opt/cockpit/releases/$hash
rm -rf "`$rel"; mkdir -p "`$rel"
tar -xzf /tmp/cockpit-$hash.tar.gz -C "`$rel"; rm /tmp/cockpit-$hash.tar.gz
export UV_PYTHON_INSTALL_DIR=/opt/cockpit/python
uv venv --python 3.14 "`$rel/.venv"
uv pip install --python "`$rel/.venv/bin/python" "`$rel"
chown -R root:root "`$rel"; chmod -R go-w "`$rel"
ln -sfn "`$rel" /opt/cockpit/app
install -m 0644 /opt/cockpit/app/deploy/server/cockpit.service /etc/systemd/system/cockpit.service
systemctl daemon-reload
if mountpoint -q /srv/cockpit; then systemctl restart cockpit; systemctl --no-pager status cockpit | head -n 5
else echo "Volume gesperrt: Release $hash liegt bereit, Start mit volume.sh entsperren"; fi
"@
    $remote = $remote -replace "`r`n", "`n"
    $remote | ssh "root@$Server" "bash -s"
    if ($LASTEXITCODE -ne 0) { throw "Ausrollen auf dem Server fehlgeschlagen" }
    Remove-Item $tmp
    Write-Host "Ausgerollt: $hash"
}
finally { Pop-Location }
