$ErrorActionPreference = "Stop"
if (-not (Get-Command tesseract -ErrorAction SilentlyContinue) -and
    -not (Test-Path -LiteralPath "C:\Program Files\Tesseract-OCR\tesseract.exe")) {
    winget install --id tesseract-ocr.tesseract --exact --silent `
        --accept-package-agreements --accept-source-agreements
}
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e ".[dev,gui,ocr]"
Write-Host "Installed. Run .\run.ps1"

