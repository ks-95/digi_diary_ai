Write-Host "Starting Digital Diary - Offline Police Station Edition..." -ForegroundColor Cyan

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SrcDir = Join-Path $RootDir "src"
$WebDir = Join-Path $RootDir "web_ui"
$VenvPython = Join-Path $RootDir "..\backend\.venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    $VenvPython = "python"
}

if (-not (Test-Path (Join-Path $WebDir "dist\index.html"))) {
    Write-Host "Building Web UI..." -ForegroundColor Yellow
    Push-Location $WebDir
    if (-not (Test-Path "node_modules")) { npm install }
    npm run build
    Pop-Location
}

$env:DEPLOYMENT_MODE = "STATION_OFFLINE"
$env:ENVIRONMENT = "development"
$env:STORAGE_BACKEND = "local"
if (-not $env:JWT_SECRET_KEY) {
    $env:JWT_SECRET_KEY = "offline-station-local-jwt-secret-key-change-in-prod-32chars"
}
if (-not $env:DB_CONNECTION) {
    $env:DB_CONNECTION = "sqlite:///./station_case_diary.db"
}

Write-Host "Launching Offline Station Server at http://127.0.0.1:8000 ..." -ForegroundColor Green
Set-Location $SrcDir
& $VenvPython -m uvicorn main:app --host 0.0.0.0 --port 8000
