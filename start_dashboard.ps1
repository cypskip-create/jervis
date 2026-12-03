# One-click launcher for the local Jervis Trading Control Center & Journal
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m trading_platform.dashboard --host 127.0.0.1 --port 8787 --open --reload
