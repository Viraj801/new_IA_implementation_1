# Prepares the Python environment for QKey AI. Safe to run again.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$venvPython = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path $venvPython)) {
    $python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
    if (-not (Test-Path $python)) {
        winget install --id Python.Python.3.13 -e --scope user --silent --accept-package-agreements --accept-source-agreements
        if (-not (Test-Path $python)) { throw 'Python 3.13 was not installed.' }
    }
    & $python -m venv (Join-Path $root '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}

& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $root 'AIEngine\requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Could not install the Python packages.' }
Write-Host 'Setup finished.'
