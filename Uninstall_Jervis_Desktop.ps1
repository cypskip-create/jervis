$ErrorActionPreference = "SilentlyContinue"
$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\JervisTerminal"
$StartMenuLnk = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Jervis Terminal.lnk"
$DesktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Jervis Terminal.lnk"
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JervisTerminal"

Remove-Item -Path $StartMenuLnk -Force
Remove-Item -Path $DesktopLnk -Force
Remove-Item -Path $RegPath -Recurse -Force
if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
}
Write-Host "Jervis Terminal Desktop App uninstalled cleanly." -ForegroundColor Yellow
