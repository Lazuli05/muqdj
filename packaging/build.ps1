# Builds dist\MuQ-DJ-Encoder\, dist\MuQ-DJ-Player\ and dist\MuQ-DJ-Tagger\ (folder apps).
# Usage: .\packaging\build.ps1 [-Only encoder|player|tagger] [-Clean] [-Python path]
param(
    [string]$Only = "",
    [switch]$Clean,
    [string]$Python = ""
)

$valid = @("encoder", "player", "tagger")
if ($Only -and ($valid -notcontains $Only)) {
    Write-Error "Invalid -Only value '$Only'. Choose one of: $($valid -join ', ')"
    exit 2
}

Set-Location (Split-Path $PSScriptRoot)
if (-not $Python) {
    if (Test-Path ".\.venv\Scripts\python.exe") {
        $Python = ".\.venv\Scripts\python.exe"
    } else {
        $Python = "python"
    }
}

$code = 0
foreach ($app in $valid) {
    if ($Only -and $Only -ne $app) { continue }
    Write-Host "=== Building MuQ DJ $app ===" -ForegroundColor Cyan
    $argsList = @("-m", "PyInstaller", "packaging\$app.spec", "--noconfirm", "--distpath", "dist", "--workpath", "build")
    if ($Clean) { $argsList += "--clean" }
    & $Python @argsList 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE }
}
exit $code
