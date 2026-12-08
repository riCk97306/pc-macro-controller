param(
    [string]$Pyw = "",
    [string]$Startup = "Y"
)

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path

# Auto-detect pythonw.exe
if (-not $Pyw -or -not (Test-Path $Pyw)) {
    $found = Get-Command pythonw -ErrorAction SilentlyContinue
    if ($found) { $Pyw = $found.Source }
}
if (-not $Pyw -or -not (Test-Path $Pyw)) {
    $candidates = @(
        "D:\Python311\pythonw.exe",
        "C:\Python311\pythonw.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python311\pythonw.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\pythonw.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python310\pythonw.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $Pyw = $c; break }
    }
}
if (-not $Pyw) {
    $Pyw = "pythonw.exe"
}

$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$startupDir = [Environment]::GetFolderPath('Startup')

# Clean up any stale shortcuts pointing to old directories
$staleShortcuts = @(
    (Join-Path $desktop "ESP32 PC Controller.lnk"),
    (Join-Path $startupDir "ESP32 Controller Silent.lnk")
)
foreach ($stale in $staleShortcuts) {
    if (Test-Path $stale) {
        try {
            Remove-Item $stale -Force -ErrorAction SilentlyContinue
            Write-Host "Cleaned up old shortcut: $stale"
        } catch {}
    }
}

# 1. Desktop Shortcut: Launches Controller & Opens Web Dashboard
$desktopLnk = Join-Path $desktop "PC Controller.lnk"
$s1 = $ws.CreateShortcut($desktopLnk)
$s1.TargetPath = $Pyw
$s1.Arguments = "`"$dir\controller.py`" --open"
$s1.WorkingDirectory = $dir
$s1.WindowStyle = 7
$s1.Description = "PC Controller Companion & Dashboard"
$s1.Save()
Write-Host "Created Desktop Shortcut: $desktopLnk"

# 2. Windows Startup Shortcut: Runs silently on boot & auto-connects to ESP32
if ($Startup.Trim().ToUpper().StartsWith('Y')) {
    $startupLnk = Join-Path $startupDir "PC Controller.lnk"
    $s2 = $ws.CreateShortcut($startupLnk)
    $s2.TargetPath = $Pyw
    $s2.Arguments = "`"$dir\controller.py`""
    $s2.WorkingDirectory = $dir
    $s2.WindowStyle = 7
    $s2.Description = "PC Controller Background Service (Auto-Find & Connect ESP32)"
    $s2.Save()
    Write-Host "Created Startup Shortcut: $startupLnk"
}
