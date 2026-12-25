$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\frontend"
Write-Host "Starting Dual-SDR Frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
npm run dev
