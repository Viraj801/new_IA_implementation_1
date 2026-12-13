# Opens VThink.SI to people on the internet, or closes it again.
#   scripts\public.ps1 -On       asks before it changes anything
#   scripts\public.ps1 -Off      closes it at once
#   scripts\public.ps1           shows whether it is open
param([switch]$On, [switch]$Off)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = Join-Path $root 'VThink.API'
$door = 8605  # the entrance for visitors, see VThink.API\Security\PublicDoor.cs
if ($On -and $Off) { throw 'Choose -On or -Off.' }

$tailscale = (Get-Command tailscale.exe -ErrorAction SilentlyContinue).Source
if (-not $tailscale) { $tailscale = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
if (-not (Test-Path $tailscale)) {
    if ($Off) {
        dotnet user-secrets remove 'Public:Host' --project $project | Out-Null
        Write-Host 'Public access is off.'
        return
    }
    throw ('Tailscale is not installed. Download it from https://tailscale.com/download, sign in with ' +
        'your own account, and run this script again.')
}

if ($Off) {
    & $tailscale funnel --https=443 off
    $closed = $LASTEXITCODE -eq 0
    dotnet user-secrets remove 'Public:Host' --project $project | Out-Null
    if (-not $closed) {
        throw 'Tailscale did not confirm that the tunnel is closed. Exit Tailscale from its icon beside the clock.'
    }
    Write-Host 'Public access is off. Restart VThink.SI to close its public entrance as well.' -ForegroundColor Green
    return
}

if (-not $On) {
    & $tailscale funnel status
    return
}

$status = & $tailscale status --json | Out-String | ConvertFrom-Json
if ($status.BackendState -ne 'Running') { throw 'Open Tailscale and sign in first.' }
$name = "$($status.Self.DNSName)".TrimEnd('.')
if ($name -notmatch '^[a-z0-9-]+(\.[a-z0-9-]+)+\.ts\.net$') {
    throw 'Tailscale gave no address for this PC. Turn on MagicDNS and HTTPS certificates in its admin page.'
}

if (-not ($status.Self.CapMap.PSObject.Properties.Name -match '(^|/)funnel$')) {
    throw ("Nothing was opened: your Tailscale account does not allow Funnel yet. Open this link, approve it, " +
        "wait a minute and run this script again:`n`n    https://login.tailscale.com/f/funnel?node=$($status.Self.ID)`n")
}

Write-Host "Anyone on the internet will be able to open the sign-in page at:`n`n    https://$name`n"
Write-Host 'Before you continue:'
Write-Host ' - Every person needs a strong password. One weak password opens the spaces of that person.'
Write-Host ' - Give each person only the spaces that this person may read.'
Write-Host ' - Your administrator account does not work there. Make an ordinary account for your own phone.'
Write-Host ' - The name of this PC is part of the address, and public lists of certificates will show it.'
Write-Host ' - Keep Windows up to date. Close it any time with: scripts\public.ps1 -Off'
if ((Read-Host "`nType YES to open it") -cne 'YES') { Write-Host 'Nothing was changed.'; return }

dotnet user-secrets set 'Public:Host' $name --project $project | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The address could not be saved. Nothing was opened.' }
& $tailscale funnel --bg --https=443 "http://127.0.0.1:$door"
if ($LASTEXITCODE -ne 0) {
    dotnet user-secrets remove 'Public:Host' --project $project | Out-Null
    throw 'Tailscale did not open the tunnel. Read its message above, then run this script again.'
}
Write-Host "`nDone. Restart VThink.SI, then open https://$name on your phone." -ForegroundColor Green
Write-Host 'The first time can take a few minutes, until the new address is known everywhere.'
