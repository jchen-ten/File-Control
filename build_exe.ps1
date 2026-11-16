<#
    Builds the standalone Windows executables for File Control.

    Usage (right-click > Run with PowerShell, or from a terminal):
        powershell -ExecutionPolicy Bypass -File build_exe.ps1

    Produces two SEPARATE programs in the "dist" folder:
        dist\FileControl.exe    -> file checking & compression only
        dist\CSVConverter.exe   -> CSV conversion only

    Each .exe runs with a simple double-click, without Python or VS Code.
#>

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "== Building the File Control executables ==" -ForegroundColor Cyan

# 1. Make sure PyInstaller is installed (idempotent).
Write-Host "Installing / updating PyInstaller..." -ForegroundColor Yellow
python -m pip install --upgrade pyinstaller
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not install PyInstaller." -ForegroundColor Red
    exit 1
}

# 2. Clean previous builds.
foreach ($dir in @("build", "dist")) {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}
foreach ($spec in @("FileControl.spec", "CSVConverter.spec")) {
    if (Test-Path $spec) { Remove-Item -Force $spec }
}

# 3a. Build File Control (file checking + compression only).
#     Startup is kept fast by:
#       * excluding the CSV Converter modules and the Excel-only dependency
#         (openpyxl) so they are not bundled or imported;
#       * --optimize 2 to ship optimized bytecode;
#       * --noupx to avoid UPX decompression overhead at launch.
#     reportlab / extract-msg stay included: they power the built-in
#     .msg -> PDF conversion of unsupported files.
Write-Host "Building FileControl.exe..." -ForegroundColor Yellow
python -m PyInstaller `
    --name "FileControl" `
    --onefile `
    --windowed `
    --noupx `
    --optimize 2 `
    --add-data "config.json;." `
    --exclude-module filecontrol.csv_converter `
    --exclude-module filecontrol.csv_gui `
    --exclude-module openpyxl `
    main.py

if ($LASTEXITCODE -ne 0) {
    Write-Host "FileControl build failed." -ForegroundColor Red
    exit 1
}

# 3b. Build CSV Converter (conversion only).
Write-Host "Building CSVConverter.exe..." -ForegroundColor Yellow
python -m PyInstaller `
    --name "CSVConverter" `
    --onefile `
    --windowed `
    --noupx `
    --optimize 2 `
    csv_main.py

if ($LASTEXITCODE -ne 0) {
    Write-Host "CSVConverter build failed." -ForegroundColor Red
    exit 1
}

# 4. Copy config.json next to the executables so the user can edit it.
Copy-Item -Path "config.json" -Destination "dist\config.json" -Force

# 5. Copy the end-user guide next to the executables, if present.
if (Test-Path "USER_GUIDE.txt") {
    Copy-Item -Path "USER_GUIDE.txt" -Destination "dist\README.txt" -Force
}

Write-Host ""
Write-Host "Done. Executables available in the 'dist' folder:" -ForegroundColor Green
Write-Host "  dist\FileControl.exe   (file checking & compression)" -ForegroundColor Green
Write-Host "  dist\CSVConverter.exe  (CSV conversion)" -ForegroundColor Green
Write-Host "You can copy the whole 'dist' folder to the user's machine." -ForegroundColor Green
