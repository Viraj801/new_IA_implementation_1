# Lets other PCs on the same private Wi-Fi reach VThink.SI sharing. Windows asks for permission.
# Run it once on each PC that shares. To undo it: allow-sharing.ps1 -Remove
param([switch]$Remove, [string]$Python)
$ErrorActionPreference = 'Stop'
$name = 'VThink.SI sharing'
$never = 'VThink.SI sharing: never on public networks'
if (-not $Python) {
    # The file that really listens, not the small starter inside .venv.
    $Python = & (Join-Path (Split-Path $PSScriptRoot -Parent) '.venv\Scripts\python.exe') -c 'import sys; print(sys._base_executable)'
}
if (-not (Test-Path $Python)) { throw 'Run scripts\setup.ps1 first.' }

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Python `"$Python`""
    if ($Remove) { $arguments += ' -Remove' }
    $run = Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw 'The firewall was not changed.' }
    if ($Remove) { Write-Host 'Done. Other PCs can no longer reach this one.'; return }
    Write-Host 'Done. Other PCs on the same private network can now reach VThink.SI sharing.'
    $public = Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq 'Public' }
    foreach ($network in $public) {
        Write-Host ("`n'$($network.Name)' is set to Public, so Windows still blocks sharing on it. If this is your own " +
            "home or office network, open Windows Settings > Network & internet > Properties of the " +
            "network, and choose Private network. Never do this in a cafe, hotel or station.") -ForegroundColor Yellow
    }
    return
}

Get-NetFirewallRule -DisplayName $name, $never -ErrorAction SilentlyContinue | Remove-NetFirewallRule
# Windows' own question makes rules for python.exe that are either too open, with every port on
# public networks, or that block sharing. They are replaced by the narrow rules below.
Get-NetFirewallApplicationFilter -Program $Python -ErrorAction SilentlyContinue | Get-NetFirewallRule |
    Where-Object { $_.Direction -eq 'Inbound' -and $_.DisplayName -eq 'python.exe' } | Remove-NetFirewallRule
if (-not $Remove) {
    # Only this program, only these two ports, only private networks, only the same network.
    $common = @{ DisplayName = $name; Direction = 'Inbound'; Action = 'Allow'; Profile = 'Private'
        Program = $Python; RemoteAddress = 'LocalSubnet' }
    New-NetFirewallRule @common -Protocol TCP -LocalPort 8602 | Out-Null
    New-NetFirewallRule @common -Protocol UDP -LocalPort 8603 | Out-Null
    # A rule that blocks always wins, even if somebody later presses Allow in Windows' own question.
    $common = @{ DisplayName = $never; Direction = 'Inbound'; Action = 'Block'; Profile = 'Public' }
    New-NetFirewallRule @common -Protocol TCP -LocalPort 8602 | Out-Null
    New-NetFirewallRule @common -Protocol UDP -LocalPort 8603 | Out-Null
}
