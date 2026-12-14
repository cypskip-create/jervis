param(
    [int]$Port = 8790,
    [switch]$Tunnel,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "python" }

$env:PYTHONPATH = Join-Path $RepoRoot "jervis_system\src"
$argsList = @("-m", "jervis_os", "--lan", "--port", "$Port")
if ($Tunnel) { $argsList += "--tunnel" }
if ($NoBrowser) { $argsList += "--no-browser" }

Write-Host "Starting Jervis Host with Jervis Connect (LAN + Mobile Remote Gateway)..." -ForegroundColor Cyan
& $PythonExe @argsList
