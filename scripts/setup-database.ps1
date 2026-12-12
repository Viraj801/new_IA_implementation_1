# Creates the login database for VThink.SI. Run once. Safe to run again: it keeps all users.
# MySQL itself asks for the administrator password. This script never sees or saves it.
param(
    [int]$Port = 3306,
    [string]$AdminUser = 'root',
    [string]$MySqlBin = 'C:\Program Files\MySQL\MySQL Server 9.3\bin',
    [switch]$NoPassword,      # only for temporary test servers
    [switch]$ShowConnection   # only for temporary test servers: print instead of saving
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

$bytes = New-Object byte[] 24
$random = [Security.Cryptography.RandomNumberGenerator]::Create()
$random.GetBytes($bytes)
$password = [BitConverter]::ToString($bytes) -replace '-', ''

$schema = Get-Content (Join-Path $root 'QKeyAI.API\Database\schema.sql') -Raw
$users = foreach ($address in 'localhost', '127.0.0.1') {
    "CREATE USER IF NOT EXISTS 'qkey_ai'@'$address' IDENTIFIED BY '$password';"
    "ALTER USER 'qkey_ai'@'$address' IDENTIFIED BY '$password';"
    "GRANT SELECT, INSERT, UPDATE, DELETE ON qkey_ai_auth.* TO 'qkey_ai'@'$address';"
}
$sql = @"
CREATE DATABASE IF NOT EXISTS qkey_ai_auth CHARACTER SET utf8mb4;
USE qkey_ai_auth;
$schema
$($users -join "`n")
"@

$file = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N') + '.sql')
try {
    [IO.File]::WriteAllText($file, $sql)
    $options = @('--no-defaults', '-h', '127.0.0.1', '-P', $Port, '-u', $AdminUser)
    if (-not $NoPassword) {
        Write-Host "Type the password of the MySQL user '$AdminUser'. Nothing appears while you type."
        $options += '-p'
    }
    & "$MySqlBin\mysql.exe" @options -e "source $($file -replace '\\', '/')"
    if ($LASTEXITCODE -ne 0) { throw 'The login database was not created. Check the password and try again.' }
}
finally {
    Remove-Item $file -ErrorAction SilentlyContinue
}

$connection = "Server=127.0.0.1;Port=$Port;User ID=qkey_ai;Password=$password;Database=qkey_ai_auth"
if ($ShowConnection) { return $connection }
# Saved in your Windows user folder, outside the project.
dotnet user-secrets set 'ConnectionStrings:Login' $connection --project (Join-Path $root 'QKeyAI.API') | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'The connection could not be saved.' }
Write-Host 'The login database is ready. Next, run scripts\start.ps1'
