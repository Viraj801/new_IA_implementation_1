# Opens the VThink.SI website to phones and PCs on the same network, or closes it again.
#   scripts\lan.ps1 -On       Windows asks for permission to change its firewall
#   scripts\lan.ps1 -Off      closes it at once
#   scripts\lan.ps1           shows whether it is open, and the address
param([switch]$On, [switch]$Off, [switch]$FirewallOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = Join-Path $root 'VThink.API'
$program = Join-Path $project 'bin\Release\net10.0\VThink.API.exe'
$door = 8606  # the entrance for the local network, see VThink.API\Security\PublicDoor.cs
$name = 'VThink.SI website'
$never = 'VThink.SI website: never on public networks'
$certificateName = 'VThink.SI on the local network'
if ($On -and $Off) { throw 'Choose -On or -Off.' }

function Get-SavedThumbprint {
    $line = dotnet user-secrets list --project $project | Where-Object { $_ -like 'Lan:Certificate = *' }
    if ($line) { ($line -split ' = ', 2)[1].Trim() }
}

function Show-Address {
    $networks = @(Get-NetIPConfiguration | Where-Object {
        $_.IPv4DefaultGateway -and "$($_.IPv4Address.IPAddress)" -match '^(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.' })
    if (-not $networks) { Write-Host 'This PC is not connected to a local network now.' -ForegroundColor Yellow }
    foreach ($network in $networks) {
        Write-Host "On devices on the same network, open:  https://$(@($network.IPv4Address)[0].IPAddress):$door" -ForegroundColor Green
        foreach ($profile in @($network.NetProfile | Where-Object { $_.NetworkCategory -eq 'Public' })) {
            Write-Host ("'$($profile.Name)' is set to Public, so Windows still blocks it. If this is your own network, " +
                "open Windows Settings > Network & internet > Properties of the network, and choose " +
                "Private network. Never do this in a cafe, hotel or station.") -ForegroundColor Yellow
        }
    }
}

function Test-Administrator {
    $identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Set-Firewall {
    Get-NetFirewallRule -DisplayName $name, $never -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    # Windows' own question makes rules for the program that open every port, or that block it.
    Get-NetFirewallApplicationFilter -Program $program -ErrorAction SilentlyContinue | Get-NetFirewallRule |
        Where-Object { $_.Direction -eq 'Inbound' } | Remove-NetFirewallRule
    if ($Off) { return }
    # Only this program, only this port, only private networks, only the same network.
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Profile Private `
        -Program $program -RemoteAddress LocalSubnet -Protocol TCP -LocalPort $door | Out-Null
    # A rule that blocks always wins, even if somebody later presses Allow in Windows' own question.
    New-NetFirewallRule -DisplayName $never -Direction Inbound -Action Block -Profile Public `
        -Protocol TCP -LocalPort $door | Out-Null
}

if ($FirewallOnly) { Set-Firewall; return }  # this script started itself with permission

if (-not ($On -or $Off)) {
    if (Get-SavedThumbprint) { Show-Address }
    else { Write-Host 'The website opens only on this PC. To open it to your local network: scripts\lan.ps1 -On' }
    return
}

if ($Off) {
    # First the setting, so it stays closed after a restart even if the firewall is not changed.
    dotnet user-secrets remove 'Lan:Certificate' --project $project | Out-Null
}

if (Test-Administrator) { Set-Firewall }
else {
    $switch = if ($On) { '-On' } else { '-Off' }
    try {
        $run = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList `
            "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" $switch -FirewallOnly"
        $changed = $run.ExitCode -eq 0
    }
    catch { $changed = $false }  # the question of Windows was answered with No
    if (-not $changed) {
        if ($Off) { throw 'The firewall was not changed. Restart VThink.SI to close the website to other devices.' }
        throw 'The firewall was not changed, so nothing was opened.'
    }
}

$own = @(Get-ChildItem Cert:\CurrentUser\My | Where-Object {
    $_.FriendlyName -eq $certificateName -and $_.Subject -eq "CN=$certificateName" })
if ($Off) {
    $own | Remove-Item
    Write-Host 'Closed. Other devices can no longer open the website.' -ForegroundColor Green
    return
}

$certificate = $own | Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date).AddDays(30) } |
    Select-Object -First 1
if (-not $certificate) {
    # The secret half stays in this Windows account and cannot be copied out.
    $certificate = New-SelfSignedCertificate -Subject "CN=$certificateName" -FriendlyName $certificateName `
        -CertStoreLocation Cert:\CurrentUser\My -KeyExportPolicy NonExportable -NotAfter (Get-Date).AddDays(800) `
        -TextExtension "2.5.29.17={text}DNS=$env:COMPUTERNAME&DNS=$env:COMPUTERNAME.local", '2.5.29.37={text}1.3.6.1.5.5.7.3.1'
}
dotnet user-secrets set 'Lan:Certificate' $certificate.Thumbprint --project $project | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The setting could not be saved. The website stays closed.' }

Write-Host "`nDone. Restart VThink.SI with: scripts\start.ps1 -Rebuild`n"
Show-Address
Write-Host "`nGood to know:"
Write-Host ' - The first time, each device warns that the certificate is not known. Continue only on your own network.'
Write-Host ' - Your administrator account works only on this PC. Make an ordinary account under People for your phone.'
Write-Host ' - The address can change when this PC joins another network. See it again with: scripts\lan.ps1'
Write-Host ' - Close it any time with: scripts\lan.ps1 -Off'
