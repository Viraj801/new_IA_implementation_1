# Copies the data of the time before doc-v1.10 (QKey) to the new names (VThink). Safe to run again.
# The old folder, keys and database are not changed. -RemoveOld removes them later, after you type YES.
param(
    [switch]$RemoveOld,
    [string]$AdminUser = 'root',
    [string]$MySqlBin = 'C:\Program Files\MySQL\MySQL Server 9.3\bin'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root '.venv\Scripts\python.exe'
$oldData, $newData = 'C:\QKeyAIData', 'C:\VThinkData'
$oldKeys = Join-Path $env:LOCALAPPDATA 'QKeyAI'
$oldSecrets = Join-Path $env:APPDATA 'Microsoft\UserSecrets\qkeyai-api'

foreach ($port in 8600, 8601) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        throw 'Stop VThink.SI first: press Ctrl+C in its window.'
    }
}
Push-Location $root
try {
    if ($RemoveOld) {
        & $python -m AIEngine.rename_data check
        if ($LASTEXITCODE -ne 0) { throw 'The new data is not complete, so nothing was removed.' }
        $found = @($oldData, $oldKeys, $oldSecrets) | Where-Object { Test-Path -LiteralPath $_ }
        Write-Host "`nThis removes for ever:"
        $found | ForEach-Object { Write-Host "  $_" }
        Write-Host '  MySQL database qkey_ai_auth and its user qkey_ai'
        Write-Host 'Your backups are kept.'
        if ((Read-Host 'Type YES to continue') -cne 'YES') { Write-Host 'Nothing was removed.'; return }
        Write-Host "Type the password of the MySQL user '$AdminUser'. Nothing appears while you type."
        & "$MySqlBin\mysql.exe" --no-defaults -h 127.0.0.1 -u $AdminUser -p -e "DROP DATABASE IF EXISTS qkey_ai_auth; DROP USER IF EXISTS 'qkey_ai'@'localhost', 'qkey_ai'@'127.0.0.1';"
        if ($LASTEXITCODE -ne 0) { throw 'The old database was not removed. No files were removed.' }
        foreach ($item in $found) { Remove-Item -LiteralPath $item -Recurse -Force }
        Write-Host 'The old data is removed.'
        return
    }
    Write-Host '1 of 2: accounts'
    & (Join-Path $PSScriptRoot 'setup-database.ps1') -CopyOld -AdminUser $AdminUser -MySqlBin $MySqlBin
    Write-Host '2 of 2: files and keys'
    & $python -m AIEngine.rename_data copy
    if ($LASTEXITCODE -ne 0) { throw 'The files were not copied. Your old data is unchanged.' }
    & (Join-Path $PSScriptRoot 'protect-data.ps1')
    Write-Host "`nFinished. Start VThink.SI with scripts\start.ps1 -Rebuild and sign in again."
    Write-Host "The old data is still in $oldData. If all is well after a week, run: scripts\rename-data.ps1 -RemoveOld"
}
finally { Pop-Location }
