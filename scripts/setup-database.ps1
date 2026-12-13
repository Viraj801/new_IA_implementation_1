# Creates the login database for VThink.SI. Run once. Safe to run again: it keeps all users.
# MySQL itself asks for the administrator password. This script never sees or saves it.
param(
    [int]$Port = 3306,
    [string]$AdminUser = 'root',
    [string]$MySqlBin = 'C:\Program Files\MySQL\MySQL Server 9.3\bin',
    [switch]$CopyOld,         # used by rename-data.ps1: also copy the accounts of the old database
    [switch]$NoPassword,      # only for temporary test servers
    [switch]$ShowConnection   # only for temporary test servers: print instead of saving
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

$bytes = New-Object byte[] 24
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
$random.GetBytes($bytes)
$password = [BitConverter]::ToString($bytes) -replace '-', ''

$schema = Get-Content (Join-Path $root 'VThink.API\Database\schema.sql') -Raw
$users = foreach ($address in 'localhost', '127.0.0.1') {
    "CREATE USER IF NOT EXISTS 'vthink'@'$address' IDENTIFIED BY '$password';"
    "ALTER USER 'vthink'@'$address' IDENTIFIED BY '$password';"
    "GRANT SELECT, INSERT, UPDATE, DELETE ON vthink_auth.* TO 'vthink'@'$address';"
}
$sql = @"
CREATE DATABASE IF NOT EXISTS vthink_auth CHARACTER SET utf8mb4;
USE vthink_auth;
$schema
$($users -join "`n")
"@
if ($CopyOld) {
    # Accounts are copied only into an empty database, so running this again changes nothing.
    # Sessions are left out: everyone signs in again once.
    $copy = foreach ($table in @(
            @('users', 'id, email, display_name, password_hash, role, is_active, failed_logins, locked_until, created_utc'),
            @('user_spaces', 'user_id, space_id'),
            @('login_history', 'id, user_id, event, address, time_utc'))) {
        "INSERT INTO $($table[0]) ($($table[1])) SELECT $($table[1]) FROM qkey_ai_auth.$($table[0]) WHERE @present = 0;"
    }
    $sql += @"

START TRANSACTION;
SET @present = (SELECT COUNT(*) FROM users);
$($copy -join "`n")
COMMIT;
SELECT CONCAT('accounts ', (SELECT COUNT(*) FROM qkey_ai_auth.users), ' ', (SELECT COUNT(*) FROM users)) AS '';
"@
}

$file = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N') + '.sql')
try {
    [IO.File]::WriteAllText($file, $sql)
    $options = @('--no-defaults', '-h', '127.0.0.1', '-P', $Port, '-u', $AdminUser)
    if (-not $NoPassword) {
        Write-Host "Type the password of the MySQL user '$AdminUser'. Nothing appears while you type."
        $options += '-p'
    }
    $output = & "$MySqlBin\mysql.exe" @options -e "source $($file -replace '\\', '/')"
    if ($LASTEXITCODE -ne 0) { throw 'The login database was not created. Check the password and try again.' }
    if ($CopyOld) {
        if ("$output" -notmatch 'accounts (\d+) (\d+)') { throw 'The number of copied accounts is not known.' }
        if ([int]$Matches[2] -lt [int]$Matches[1]) { throw "Only $($Matches[2]) of $($Matches[1]) accounts are in the new database." }
        if (-not $ShowConnection) { Write-Host "Accounts in the old database: $($Matches[1]), in the new one: $($Matches[2])" }
    }
}
finally {
    Remove-Item $file -ErrorAction SilentlyContinue
}

$connection = "Server=127.0.0.1;Port=$Port;User ID=vthink;Password=$password;Database=vthink_auth"
if ($ShowConnection) { return $connection }
# Saved in your Windows user folder, outside the project.
dotnet user-secrets set 'ConnectionStrings:Login' $connection --project (Join-Path $root 'VThink.API') | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The connection could not be saved.' }
Write-Host 'The login database is ready. Next, run scripts\start.ps1'
