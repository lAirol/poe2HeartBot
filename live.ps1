param(
    [ValidateRange(1, 100000)][int]$Limit = 1,
    [switch]$Prepared
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $options = @('--live', '--limit', "$Limit")
    if ($Prepared) { $options += '--prepared' }
    & .\.venv\Scripts\python.exe -X utf8 -m heartwell.cli @options
    if ($LASTEXITCODE -ne 0) { throw 'Heartwell stopped. Check the message above.' }
} finally {
    Pop-Location
}
