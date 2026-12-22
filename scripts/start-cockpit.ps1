<#
Starts the cockpit on this PC.

Reads settings (never secrets) from an env file outside the repository, checks that the encrypted data drive is
unlocked, runs the self-test and serves on 127.0.0.1. Secrets stay in the Windows Credential Manager; a line that
looks like a secret in the env file stops the script.

  powershell -ExecutionPolicy Bypass -File scripts\start-cockpit.ps1 -EnvFile P:\cockpit-notizen\cockpit.env
#>
param(
    [string]$EnvFile = "P:\cockpit-notizen\cockpit.env",
    [int]$Port = 8040
)
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $EnvFile)) {
    Write-Host "Einstellungsdatei nicht gefunden: $EnvFile"
    Write-Host "Ist das Laufwerk P: eingebunden und entsperrt? (Doppelklick auf die .vhdx, dann Kennwort)"
    exit 2
}
foreach ($line in Get-Content -LiteralPath $EnvFile -Encoding UTF8) {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#")) { continue }
    $i = $t.IndexOf("=")
    if ($i -lt 1) { Write-Host "Zeile ohne '=': $t"; exit 2 }
    $name = $t.Substring(0, $i).Trim()
    $value = $t.Substring($i + 1).Trim()
    if (-not $name.StartsWith("COCKPIT_")) { Write-Host "Nur COCKPIT_-Einstellungen erlaubt: $name"; exit 2 }
    if ($name -match "(PASSPHRASE|SECRET|_KEY|TOKEN|PASSWORD|PIN)$" -and -not $name.EndsWith("_FILE")) {
        Write-Host "$name sieht nach einem Geheimnis aus. Geheimnisse gehören in den Tresor: python -m cockpit set-secret"
        exit 2
    }
    Set-Item -Path "Env:$name" -Value $value
}
if (-not $env:COCKPIT_DATA_DIR -or -not (Test-Path -LiteralPath $env:COCKPIT_DATA_DIR)) {
    Write-Host "Datenordner nicht erreichbar: $env:COCKPIT_DATA_DIR (Laufwerk entsperrt?)"
    exit 2
}
& $python -m cockpit check | Out-Null
if ($LASTEXITCODE -ne 0) { & $python -m cockpit check; Write-Host "Selbsttest fehlgeschlagen, Start abgebrochen."; exit 1 }
& $python -m cockpit serve --port $Port
