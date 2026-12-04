param(
    [int]$Port = 8790,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$env:PYTHONPATH = Join-Path $PSScriptRoot "src"
$argsList = @("-m", "jervis_os", "--mode", "mt5_armed", "--bridge-mode", "live_mt5_common", "--port", "$Port")
if ($NoBrowser) {
    $argsList += "--no-browser"
}

Write-Host "Starting Jervis Trading System at http://127.0.0.1:$Port" -ForegroundColor Cyan
& $PythonExe @argsList
