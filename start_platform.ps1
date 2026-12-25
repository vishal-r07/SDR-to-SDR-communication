$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
Write-Host "Launching Dual-SDR Communication & Validation Platform..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "$PSScriptRoot\start_backend.ps1"
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "$PSScriptRoot\start_frontend.ps1"
Start-Sleep -Seconds 2
Start-Process "http://127.0.0.1:5173"
