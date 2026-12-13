# Brings back a backup: files, chats, voices, the model and the login accounts.
# Your present data folder is kept beside the restored one and is never deleted.
param([Parameter(Mandatory)][string]$Backup, [switch]$Yes)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$data = if ($env:VTHINK_DATA_ROOT) { $env:VTHINK_DATA_ROOT } else { 'C:\VThinkData' }
$Backup = (Resolve-Path -LiteralPath $Backup).Path

foreach ($port in 8600, 8601) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        throw 'Stop VThink.SI first: press Ctrl+C in its window.'
    }
}
if (-not $Yes) {
    Write-Host 'This replaces the present files, chats, voices and login accounts with those in the backup.'
    if ((Read-Host 'Type YES to continue') -cne 'YES') { Write-Host 'Nothing was changed.'; return }
}
dotnet build (Join-Path $root 'VThink.API') -c Release -v q --nologo
if ($LASTEXITCODE -ne 0) { throw 'The API could not be built.' }
Push-Location $root
try {
    & $python -m AIEngine.backup unpack $Backup
    if ($LASTEXITCODE -ne 0) { throw 'Nothing was changed.' }
    $old = Join-Path "$data.restoring" 'login.before-restore.json'
    Push-Location (Join-Path $root 'VThink.API')
    try {
        dotnet run -c Release --no-build --no-launch-profile -- `
            --restore-login "$data.restoring\login.json" --keep-old-login $old
        if ($LASTEXITCODE -ne 0) { throw 'Nothing was changed.' }
    }
    finally { Pop-Location }
    & $python -m AIEngine.backup switch
    if ($LASTEXITCODE -ne 0) {
        throw "The accounts were restored but the files were not. Close other programs and run: $python -m AIEngine.backup switch"
    }
}
finally { Pop-Location }
& (Join-Path $PSScriptRoot 'protect-data.ps1')
Write-Host 'Finished. Start VThink.SI with scripts\start.ps1 and sign in again.'