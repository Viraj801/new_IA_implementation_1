# Prepares Python, Tesseract and its language files for VThink.SI. Safe to run again.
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
# Picture reading (OCR). Windows may ask for permission to install it.
if (-not (Test-Path "$env:ProgramFiles\Tesseract-OCR\tesseract.exe")) {
    winget install --id UB-Mannheim.TesseractOCR -e --silent --accept-package-agreements --accept-source-agreements
    if (-not (Test-Path "$env:ProgramFiles\Tesseract-OCR\tesseract.exe")) { throw 'Tesseract was not installed.' }
}
$languages = @{
    eng = '8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba'
    hin = 'bd2e65a2184af08a167b0be2439e91fa5edbc4394399ca2f692b843ae26e78d6'
}
$folder = Join-Path $env:LOCALAPPDATA 'QKeyAI\tessdata'
New-Item -ItemType Directory -Force $folder | Out-Null
foreach ($language in $languages.Keys) {
    $file = Join-Path $folder "$language.traineddata"
    if ((Test-Path $file) -and (Get-FileHash $file).Hash -eq $languages[$language]) { continue }
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -UseBasicParsing "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/4.1.0/$language.traineddata" -OutFile "$file.tmp"
    if ((Get-FileHash "$file.tmp").Hash -ne $languages[$language]) {
        Remove-Item "$file.tmp"
        throw "The $language language file did not match its expected checksum."
    }
    Move-Item -Force "$file.tmp" $file
}
Write-Host 'Setup finished.'
