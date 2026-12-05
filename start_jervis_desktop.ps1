param(
    [int]$Port = 8790,
    [switch]$Silent,
    [switch]$CreateDesktopShortcut
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$VenvPyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$PythonExe = if ($Silent -and (Test-Path $VenvPyw)) { $VenvPyw } elseif (Test-Path $VenvPy) { $VenvPy } else { "python" }
$IconPath = Join-Path $Root "jervis_system\src\jervis_os\web\static\jervis_icon.ico"

$env:PYTHONPATH = Join-Path $Root "jervis_system\src"

if ($CreateDesktopShortcut) {
    # Ensure icon exists first
    & $VenvPy -c "from pathlib import Path; from jervis_os.desktop import ensure_app_icon; ensure_app_icon(Path(r'$IconPath'))"
    $DesktopDir = [Environment]::GetFolderPath("Desktop")
    $LnkPath = Join-Path $DesktopDir "Jervis Terminal.lnk"
    $Wsh = New-Object -ComObject WScript.Shell
    $Sc = $Wsh.CreateShortcut($LnkPath)
    $Sc.TargetPath = "wscript.exe"
    $Sc.Arguments = "`"$(Join-Path $Root 'Launch_Jervis_Desktop.vbs')`""
    $Sc.WorkingDirectory = $Root
    $Sc.Description = "Jervis Autonomous Trading Terminal — Native Desktop App"
    if (Test-Path $IconPath) { $Sc.IconLocation = $IconPath }
    $Sc.Save()
    Write-Host "Created Windows Desktop shortcut: $LnkPath" -ForegroundColor Green
    exit 0
}

if ($Silent) {
    Start-Process -FilePath $PythonExe -ArgumentList @("-m", "jervis_os", "--desktop", "--port", "$Port") -WorkingDirectory $Root -WindowStyle Hidden
} else {
    & $PythonExe -m jervis_os --desktop --port "$Port"
}
