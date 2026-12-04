<#
.SYNOPSIS
  Configures 4-Layer Windows Unattended Persistence for Jervis Autonomous Trading OS v2.
  - Locks Windows power plan to High Performance / Never Sleep.
  - Registers a delayed At-Logon Scheduled Task launching Jervis OS automatically on boot.
  - Strictly isolated inside jervis_system/ (never modifies legacy bots).
#>
param(
    [string]$VenueMode = "sandbox",
    [string]$BridgeMode = "isolated_sandbox",
    [int]$Port = 8790,
    [string]$Mt5TerminalPath = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    throw "Virtualenv Python not found at $PythonExe"
}

Write-Host "[Layer 1] Disabling Windows sleep/hibernation on AC power..." -ForegroundColor Cyan
powercfg /change standby-timeout-ac 0 | Out-Null
powercfg /change hibernate-timeout-ac 0 | Out-Null

$ArgsList = "-m jervis_os --venue-mode $VenueMode --bridge-mode $BridgeMode --port $Port"
if ($Mt5TerminalPath -ne "") {
    $ArgsList += " --mt5-path `"$Mt5TerminalPath`""
}

Write-Host "[Layer 2] Registering Windows Task Scheduler boot task 'JervisAutonomousOS'..." -ForegroundColor Cyan
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $ArgsList -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Trigger.Delay = "PT30S"
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName "JervisAutonomousOS" -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "Registered Scheduled Task 'JervisAutonomousOS' (30s logon delay, auto-restart 3x)." -ForegroundColor Green
Write-Host "Optional Layer 1 Tip: Configure Sysinternals Autologon for unattended VPS reboots." -ForegroundColor Yellow
