# Makes AI PC Assistant a real Windows app: a .lnk on the Desktop and in the Start Menu,
# pointing at this project's own Python (no console window) with the app icon.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
param(
    [switch]$Uninstall,
    [switch]$NoDesktop,
    [switch]$NoStartMenu
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$name = "AI PC Assistant"

# The shortcut runs pythonw.exe from the project's venv: no console, right packages.
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    $pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
}
if (-not $Uninstall -and -not $pythonw) {
    throw "No pythonw.exe found. Create the venv first: python -m venv .venv"
}
$main = Join-Path $root "main.py"
$icon = Join-Path $root "assets\app.ico"
if (-not (Test-Path $icon)) {
    Write-Host "No icon yet - run: .venv\Scripts\python.exe tools\make_icon.py"
}

$places = @()
if (-not $NoDesktop)    { $places += [Environment]::GetFolderPath("Desktop") }
if (-not $NoStartMenu)  { $places += [Environment]::GetFolderPath("Programs") }

$shell = New-Object -ComObject WScript.Shell
foreach ($place in $places) {
    $lnkPath = Join-Path $place "$name.lnk"
    if ($Uninstall) {
        if (Test-Path $lnkPath) { Remove-Item $lnkPath; Write-Host "removed $lnkPath" }
        continue
    }
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath = $pythonw
    $lnk.Arguments = "`"$main`""
    $lnk.WorkingDirectory = $root
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Description = "AI PC Assistant - the launcher for everything on this PC"
    $lnk.Save()
    # Read it back: a shortcut that saved but points nowhere is worse than none.
    $check = $shell.CreateShortcut($lnkPath)
    if ($check.TargetPath -ne $pythonw) {
        throw "The shortcut did not save its target ($lnkPath)"
    }
    Write-Host "created $lnkPath -> $($check.TargetPath)"
}
