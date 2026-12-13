# Starts VThink.SI and opens it in the browser. Press Ctrl+C to stop.
param([switch]$NoBrowser, [switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$address = 'http://localhost:8600'
& (Join-Path $PSScriptRoot 'protect-data.ps1')

foreach ($port in 8600, 8601) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        throw "VThink.SI is already running, or another program uses port $port."
    }
}
if ($Rebuild -or -not (Test-Path (Join-Path $root 'VThink.API\wwwroot\index.html'))) {
    Push-Location (Join-Path $root 'VThink.Web')
    try {
        npm.cmd ci
        if ($LASTEXITCODE -eq 0) { npm.cmd run build }
        if ($LASTEXITCODE -ne 0) { throw 'The web pages could not be built.' }
    }
    finally { Pop-Location }
}
dotnet build (Join-Path $root 'VThink.API') -c Release -v q --nologo
if ($LASTEXITCODE -ne 0) { throw 'The API could not be built.' }

# A new key each time, known only to these two programs.
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$key = [BitConverter]::ToString($bytes) -replace '-', ''
$env:VTHINK_ENGINE_KEY = $key
$env:Engine__Key = $key
$env:VTHINK_PARENT = $PID
$engine = $null
try {
    $engine = Start-Process (Join-Path $root '.venv\Scripts\python.exe') -ArgumentList '-m', 'AIEngine.service' `
        -WorkingDirectory $root -NoNewWindow -PassThru
    Write-Host "VThink.SI is starting at $address  (press Ctrl+C to stop)"
    & (Join-Path $PSScriptRoot 'lan.ps1')
    if (-not $NoBrowser) {
        Start-Job { param($url) for ($i = 0; $i -lt 60; $i++) {
            try { Invoke-WebRequest "$url/api/status" -UseBasicParsing | Out-Null; Start-Process $url; return }
            catch { Start-Sleep 1 } } } -ArgumentList $address | Out-Null
    }
    Push-Location (Join-Path $root 'VThink.API')
    dotnet run -c Release --no-build --no-launch-profile
}
finally {
    Pop-Location -ErrorAction SilentlyContinue
    if ($engine) { taskkill.exe /PID $engine.Id /T /F 2>$null | Out-Null }
    Remove-Item Env:VTHINK_ENGINE_KEY, Env:Engine__Key, Env:VTHINK_PARENT -ErrorAction SilentlyContinue
}
