param(
    [int]$Port = 8790,
    [switch]$Tunnel,
    [switch]$NoBrowser,
    [switch]$ReplaceAll
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) { $PythonExe = "python" }

# Automatically clear any existing 0.0.0.0:<Port> LAN listener so restart never fails with WinError 10048
$listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listeners) {
    $lanPids = $listeners | Where-Object { $_.LocalAddress -eq "0.0.0.0" -or $_.LocalAddress -eq "::" } | Select-Object -ExpandProperty OwningProcess -Unique
    $targetPids = if ($ReplaceAll) {
        $listeners | Select-Object -ExpandProperty OwningProcess -Unique
    } else {
        $lanPids
    }
    foreach ($procId in $targetPids) {
        if ($procId -and $procId -gt 0) {
            Write-Host "Stopping existing Jervis LAN listener PID $procId on port $Port..." -ForegroundColor Yellow
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        }
    }
    if ($targetPids) {
        Start-Sleep -Seconds 1
    }
}

$env:PYTHONPATH = Join-Path $RepoRoot "jervis_system\src"
$argsList = @("-m", "jervis_os", "--lan", "--port", "$Port")
if ($Tunnel) { $argsList += "--tunnel" }
if ($NoBrowser) { $argsList += "--no-browser" }

Write-Host "Starting Jervis Host with Jervis Connect (LAN + Mobile Remote Gateway)..." -ForegroundColor Cyan
& $PythonExe @argsList
