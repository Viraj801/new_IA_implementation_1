# Lets only your Windows account, administrators and Windows itself open the data folder.
# start.ps1 runs this each time. It does not change any file content.
param([string]$Folder = $(if ($env:QKEYAI_DATA_ROOT) { $env:QKEYAI_DATA_ROOT } else { 'C:\QKeyAIData' }))
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Folder | Out-Null
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User
$allowed = @($me.Value, 'S-1-5-18', 'S-1-5-32-544')  # you, Windows, administrators
$acl = Get-Acl -LiteralPath $Folder
$current = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) |
    ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique)
if ($acl.AreAccessRulesProtected -and -not (Compare-Object $current ($allowed | Sort-Object -Unique))) { return }
$rules = $allowed | ForEach-Object { "*${_}:(OI)(CI)F" }
icacls.exe $Folder /inheritance:r /grant:r @rules /Q | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The data folder could not be protected: $Folder" }
foreach ($other in $current | Where-Object { $_ -notin $allowed }) {
    icacls.exe $Folder /remove "*$other" /Q | Out-Null
}
Write-Host "Protected: only your Windows account and administrators can open $Folder"