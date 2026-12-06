# Builds dist\MuQ-DJ-Encoder\, dist\MuQ-DJ-Player\ and dist\MuQ-DJ-Tagger\ (folder apps). Pass "encoder", "player" or "tagger" to build one.
param([string]$Only = "")
Set-Location (Split-Path $PSScriptRoot)
$code = 0
foreach ($app in @("encoder", "player", "tagger")) {
    if ($Only -and $Only -ne $app) { continue }
    & .\.venv\Scripts\python.exe -m PyInstaller "packaging\$app.spec" --noconfirm --distpath dist --workpath build 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE }
}
exit $code
