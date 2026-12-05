param(
    [int]$Port = 8790,
    [switch]$NoBrowser,
    [switch]$Desktop
)

$ErrorActionPreference = "Stop"
$PythonExe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$env:PYTHONPATH = Join-Path $PSScriptRoot "jervis_system\src"
$argsList = @("-m", "jervis_os", "--port", "$Port")
if ($Desktop) {
    $argsList += "--desktop"
} elseif ($NoBrowser) {
    $argsList += "--no-browser"
}

& $PythonExe @argsList
