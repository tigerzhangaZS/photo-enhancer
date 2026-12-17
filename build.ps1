# PhotoEnhancer build script (Windows)
# Usage: powershell -ExecutionPolicy Bypass -File build.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== Cleaning old build ==" -ForegroundColor Cyan
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

Write-Host "== Running PyInstaller ==" -ForegroundColor Cyan
python -m PyInstaller PhotoEnhancer.spec --noconfirm --clean

if ($LASTEXITCODE -ne 0) {
    Write-Host "Build FAILED" -ForegroundColor Red
    exit 1
}

$exe = Join-Path $PSScriptRoot "dist\PhotoEnhancer\PhotoEnhancer.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Missing $exe" -ForegroundColor Red
    exit 1
}

$size = [math]::Round((Get-ChildItem -Recurse "dist\PhotoEnhancer" | Measure-Object -Property Length -Sum).Sum / 1MB, 1)
Write-Host "== Build OK ==" -ForegroundColor Green
Write-Host "Executable: $exe"
Write-Host "Total size: $size MB"
Write-Host ""
Write-Host "Note: first launch downloads rembg model (~170MB) to %USERPROFILE%\.u2net\"
