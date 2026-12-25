<#
.SYNOPSIS
  Build portable Windows GUI distribution (LightroomRawToolkit-win-x64.zip) via PyInstaller.
  Bundles Darkroom icon, app assets, and tools/exiftool.exe (if present or auto-installed).
  Must be saved as UTF-8 with BOM for Windows PowerShell 5.1 compatibility.
#>
param(
    [string]$PythonExe = '',
    [switch]$SkipExifToolInstall
)

$ErrorActionPreference = 'Continue'
$scriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$rootDir = [IO.Path]::GetDirectoryName($scriptDir.TrimEnd('\', '/'))
Set-Location $rootDir

if (-not $PythonExe) {
    foreach ($cand in @(Get-Command python.exe -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })) {
        if ($cand -match 'WindowsApps') { continue }
        & $cand -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PySide6','PIL','send2trash')) else 1)"
        if ($LASTEXITCODE -eq 0) { $PythonExe = $cand; break }
    }
    if (-not $PythonExe) {
        Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*" -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            $exe = Join-Path $_.FullName 'python.exe'
            if (-not $PythonExe -and (Test-Path $exe)) {
                & $exe -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PySide6','PIL','send2trash')) else 1)"
                if ($LASTEXITCODE -eq 0) { $PythonExe = $exe }
            }
        }
    }
}
if (-not $PythonExe) {
    throw "No Python 3.10+ interpreter found with PySide6, Pillow, and send2trash installed."
}
Write-Host "Using Python: $PythonExe"

& $PythonExe -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing PyInstaller..."
    & $PythonExe -m pip install pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Failed to install pyinstaller" }
}

if (-not $SkipExifToolInstall -and -not (Test-Path (Join-Path $rootDir 'tools\exiftool.exe'))) {
    Write-Host "Installing ExifTool into tools/..."
    powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $rootDir 'scripts\Install-ExifTool.ps1')
    if ($LASTEXITCODE -ne 0) { throw "Install-ExifTool.ps1 failed" }
}

Write-Host "=== 1. Verifying Icon Assets ==="
if (-not (Test-Path (Join-Path $rootDir 'app\assets\app_icon.ico')) -or -not (Test-Path (Join-Path $rootDir 'app\assets\app_icon.png'))) {
    & $PythonExe -m app.ui.icons
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }
}

if (-not $SkipExifToolInstall -and -not (Test-Path (Join-Path $rootDir 'tools\exiftool.exe'))) {
    throw "Expected bundled ExifTool missing at tools\exiftool.exe"
}

Write-Host "=== 2. Building Portable Bundle via PyInstaller ==="
$ErrorActionPreference = 'Stop'
if (Test-Path (Join-Path $rootDir 'build')) { Remove-Item (Join-Path $rootDir 'build') -Recurse -Force }
if (Test-Path (Join-Path $rootDir 'dist')) { Remove-Item (Join-Path $rootDir 'dist') -Recurse -Force }
$ErrorActionPreference = 'Continue'

& $PythonExe -m PyInstaller --clean --noconfirm (Join-Path $rootDir 'packaging\LightroomRawToolkit.spec')
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$builtExe = Join-Path $rootDir 'dist\LightroomRawToolkit\LightroomRawToolkit.exe'
if (-not (Test-Path $builtExe)) {
    throw "Expected built executable missing: $builtExe"
}

Write-Host "=== 3. Verifying Built Executable (--offline-self-test) ==="
$env:QT_QPA_PLATFORM = 'offscreen'
& $builtExe --offline-self-test
if ($LASTEXITCODE -ne 0) { throw "Built executable offline-self-test failed with code $LASTEXITCODE" }

Write-Host "=== 4. Creating Portable Zip ==="
$ErrorActionPreference = 'Stop'
$zipPath = Join-Path $rootDir 'dist\LightroomRawToolkit-win-x64.zip'
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Compress-Archive -Path (Join-Path $rootDir 'dist\LightroomRawToolkit') -DestinationPath $zipPath -CompressionLevel Optimal
Write-Host ("Built portable archive: " + $zipPath + " (" + [math]::Round((Get-Item $zipPath).Length / 1MB, 2) + " MB)")
