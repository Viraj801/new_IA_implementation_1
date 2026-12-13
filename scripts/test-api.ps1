# Tests the API with a temporary MySQL server. Your own MySQL data is never used.
param([string]$MySqlBin = 'C:\Program Files\MySQL\MySQL Server 9.3\bin')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$folder = Join-Path ([IO.Path]::GetTempPath()) ("vthink-test-" + [guid]::NewGuid().ToString('N'))
$port = 33990
$server = $null
try {
    New-Item -ItemType Directory $folder | Out-Null
    $create = Start-Process "$MySqlBin\mysqld.exe" -Wait -PassThru -WindowStyle Hidden -ArgumentList `
        '--no-defaults', '--initialize-insecure', "`"--datadir=$folder\data`""
    if ($create.ExitCode -ne 0) { throw 'Could not create the temporary MySQL.' }
    $server = Start-Process "$MySqlBin\mysqld.exe" -PassThru -WindowStyle Hidden -ArgumentList `
        '--no-defaults', "`"--datadir=$folder\data`"", "--port=$port", '--bind-address=127.0.0.1', '--mysqlx=OFF', '--no-monitor'
    $mysql = @('--no-defaults', '-u', 'root', '-h', '127.0.0.1', '-P', $port)
    $ready = $false
    for ($try = 0; $try -lt 60 -and -not $ready; $try++) {
        Start-Sleep -Milliseconds 500
        $check = Start-Process "$MySqlBin\mysqladmin.exe" -ArgumentList ($mysql + 'ping') -Wait -PassThru `
            -WindowStyle Hidden
        $ready = $check.ExitCode -eq 0
    }
    if (-not $ready) { throw 'The temporary MySQL did not start.' }
    & "$MySqlBin\mysql.exe" @mysql -e "CREATE DATABASE vthink_auth"
    $schema = (Join-Path $root 'VThink.API\Database\schema.sql') -replace '\\', '/'
    & "$MySqlBin\mysql.exe" @mysql vthink_auth -e "source $schema"
    if ($LASTEXITCODE -ne 0) { throw 'The database script failed.' }
    $env:VTHINK_TEST_DB = "Server=127.0.0.1;Port=$port;User ID=root;Database=vthink_auth"
    dotnet test (Join-Path $root 'VThink.API.Tests') --nologo
    $result = $LASTEXITCODE
}
finally {
    $env:VTHINK_TEST_DB = $null
    if ($server) { Stop-Process -Id $server.Id -Force; $server.WaitForExit() }
    Remove-Item -Recurse -Force $folder -ErrorAction SilentlyContinue
}
exit $result
