<#
.SYNOPSIS
    Builds and installs Jervis Terminal as a native Windows Desktop App (.exe).
.DESCRIPTION
    1. Ensures the multi-resolution amber/obsidian Jervis `.ico` icon is generated.
    2. Compiles `JervisTerminal.exe` (native Windows WinExe GUI launcher with embedded icon & single-instance focus).
    3. Installs into `%LOCALAPPDATA%\Programs\JervisTerminal\` (standard per-user Windows App path, no Admin needed).
    4. Creates Start Menu entry (`Jervis Terminal`), Windows Desktop shortcut, and repo shortcut.
    5. Registers `Jervis Terminal` in Windows Settings -> Apps -> Installed Apps with one-click Uninstall.
#>
param(
    [int]$Port = 8790,
    [switch]$SkipDesktopShortcut
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
$VenvPyw = Join-Path $Root ".venv\Scripts\pythonw.exe"
$SrcDir = Join-Path $Root "jervis_system\src"
$IconSrc = Join-Path $SrcDir "jervis_os\web\static\jervis_icon.ico"
$CsSrc = Join-Path $Root "jervis_system\desktop_launcher\JervisTerminal.cs"

if (-not (Test-Path $VenvPyw)) {
    throw "Python desktop runtime not found at: $VenvPyw"
}

# 1. Ensure custom .ico exists
$env:PYTHONPATH = $SrcDir
& $VenvPy -c "from pathlib import Path; from jervis_os.desktop import ensure_app_icon; ensure_app_icon(Path(r'$IconSrc'))"

# 1b. Install official cloudflared binary into %LOCALAPPDATA%\JervisTerminal\bin\ for zero-terminal mobile auto-connect
$BinDir = Join-Path $env:LOCALAPPDATA "JervisTerminal\bin"
New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
$CloudflaredExe = Join-Path $BinDir "cloudflared.exe"
if (-not (Test-Path $CloudflaredExe)) {
    Write-Host "Installing cloudflared for automatic remote mobile connect..." -ForegroundColor Cyan
    try {
        Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $CloudflaredExe -UseBasicParsing
    } catch {
        Write-Host "Note: Could not download cloudflared during install (Jervis Desktop will retry automatically at launch)." -ForegroundColor Yellow
    }
}

# 2. Locate Windows .NET C# compiler
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) {
    $Csc = "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
}
if (-not (Test-Path $Csc)) {
    throw "Windows C# compiler (csc.exe) not found."
}

# 3. Install directory: %LOCALAPPDATA%\Programs\JervisTerminal
$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\JervisTerminal"
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

$ExePath = Join-Path $InstallDir "JervisTerminal.exe"
$InstalledIcon = Join-Path $InstallDir "jervis_icon.ico"
Copy-Item -Path $IconSrc -Destination $InstalledIcon -Force

Write-Host "Compiling native Windows application: $ExePath ..." -ForegroundColor Cyan
& $Csc /nologo /optimize+ /target:winexe "/win32icon:$InstalledIcon" "/out:$ExePath" /reference:System.Windows.Forms.dll "$CsSrc"
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $ExePath)) {
    throw "Failed to compile JervisTerminal.exe"
}

# Also copy .exe into workspace root for convenient direct double-click
$LocalExe = Join-Path $Root "JervisTerminal.exe"
Copy-Item -Path $ExePath -Destination $LocalExe -Force

# 4. Write install.json in BOTH InstallDir and Root
$InstallCfg = @{
    app_name       = "Jervis Terminal"
    version        = "2.0.0"
    workspace_root = $Root
    pythonw        = $VenvPyw
    pythonpath     = $SrcDir
    port           = "$Port"
} | ConvertTo-Json -Depth 3

Set-Content -Path (Join-Path $InstallDir "install.json") -Value $InstallCfg -Encoding UTF8
Set-Content -Path (Join-Path $Root "install.json") -Value $InstallCfg -Encoding UTF8

# Copy uninstaller into InstallDir
$UninstallSrc = Join-Path $Root "Uninstall_Jervis_Desktop.ps1"
$UninstallInstalled = Join-Path $InstallDir "Uninstall_Jervis_Desktop.ps1"
if (Test-Path $UninstallSrc) {
    Copy-Item -Path $UninstallSrc -Destination $UninstallInstalled -Force
}

# 5. Create Start Menu, Desktop & Repo shortcuts pointing directly to JervisTerminal.exe
function New-JervisShortcut([string]$ShortcutPath) {
    $Wsh = New-Object -ComObject WScript.Shell
    $Sc = $Wsh.CreateShortcut($ShortcutPath)
    $Sc.TargetPath = $ExePath
    $Sc.WorkingDirectory = $InstallDir
    $Sc.Description = "Jervis Autonomous Trading Terminal — Native Windows Desktop App"
    $Sc.IconLocation = "$ExePath,0"
    $Sc.Save()
}

$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$StartMenuLnk = Join-Path $StartMenuDir "Jervis Terminal.lnk"
New-JervisShortcut $StartMenuLnk

$RepoLnk = Join-Path $Root "Jervis Terminal.lnk"
New-JervisShortcut $RepoLnk

$DesktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Jervis Terminal.lnk"
if (-not $SkipDesktopShortcut) {
    New-JervisShortcut $DesktopLnk
}

# 6. Register in Windows Settings -> Apps -> Installed Apps (HKCU Uninstall registry)
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\JervisTerminal"
New-Item -Path $RegPath -Force | Out-Null
Set-ItemProperty -Path $RegPath -Name "DisplayName" -Value "Jervis Terminal"
Set-ItemProperty -Path $RegPath -Name "DisplayVersion" -Value "2.0.0"
Set-ItemProperty -Path $RegPath -Name "Publisher" -Value "Jervis Autonomous Trading OS"
Set-ItemProperty -Path $RegPath -Name "DisplayIcon" -Value "$ExePath,0"
Set-ItemProperty -Path $RegPath -Name "InstallLocation" -Value $InstallDir
Set-ItemProperty -Path $RegPath -Name "UninstallString" -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$UninstallInstalled`""
Set-ItemProperty -Path $RegPath -Name "NoModify" -Value 1 -Type DWord
Set-ItemProperty -Path $RegPath -Name "NoRepair" -Value 1 -Type DWord

Write-Host ""
Write-Host "Jervis Terminal Desktop App installed successfully!" -ForegroundColor Green
Write-Host "  App Binary   : $ExePath"
Write-Host "  Start Menu   : $StartMenuLnk (Press Windows key -> type 'Jervis Terminal')"
if (-not $SkipDesktopShortcut) {
    Write-Host "  Desktop Icon : $DesktopLnk (Double-click to launch, or right-click -> Pin to taskbar)"
}
Write-Host "  Installed In : Windows Settings -> Apps -> Installed Apps"
