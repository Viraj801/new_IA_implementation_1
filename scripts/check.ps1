# Runs every automatic check. Use it before saving work to main. Your own data is never used.
$root = Split-Path $PSScriptRoot -Parent
$results = [ordered]@{}

function Test-Part([string]$name, [scriptblock]$work) {
    Write-Host "`n== $name ==" -ForegroundColor Cyan
    $global:LASTEXITCODE = 1  # a part that cannot even start has not passed
    try { & $work | Out-Host } catch { Write-Host $_ -ForegroundColor Red; $global:LASTEXITCODE = 1 }
    $script:results[$name] = $LASTEXITCODE -eq 0
}

Push-Location $root
try {
    Test-Part 'AI engine, areas and contracts' {
        & (Join-Path $root '.venv\Scripts\python.exe') -m pytest -q
    }
    Test-Part 'Web pages' {
        Push-Location (Join-Path $root 'QKeyAI.Web')
        try {
            if (-not (Test-Path 'node_modules')) { npm.cmd ci }
            npx.cmd tsc --noEmit
        }
        finally { Pop-Location }
    }
    Test-Part 'Login, permissions and calls to the engine' {
        & (Join-Path $PSScriptRoot 'test-api.ps1')
    }
}
finally { Pop-Location }

Write-Host ''
foreach ($name in $results.Keys) {
    if ($results[$name]) { Write-Host "Passed  $name" -ForegroundColor Green }
    else { Write-Host "FAILED  $name" -ForegroundColor Red }
}
exit [int]($results.Values -contains $false)
