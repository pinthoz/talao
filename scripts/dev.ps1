# Work on the page with instant reloads: starts the app (FastAPI, port 8790) in its
# own window if it is not running yet, then the Vite dev server here
# (http://localhost:5173), which forwards /api and /v1 to the app.
# For everyday use you do not need this: .\scripts\start.ps1 serves the built page.
param([int]$Port = 8790)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

$running = $false
try { $running = (Invoke-RestMethod "http://127.0.0.1:$Port/v1/health" -TimeoutSec 2).status -eq "ok" } catch { }
if (-not $running) {
    Write-Host "Starting the app on port $Port in its own window..."
    Start-Process powershell.exe -WorkingDirectory $Root -ArgumentList @(
        "-NoExit", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Root "scripts\start.ps1"), "-Port", "$Port")
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Seconds 1
        try { $running = (Invoke-RestMethod "http://127.0.0.1:$Port/v1/health" -TimeoutSec 2).status -eq "ok" } catch { }
    } until ($running -or (Get-Date) -gt $deadline)
    if (-not $running) { Write-Warning "The app did not answer on port $Port; look at its window." }
}

Set-Location (Join-Path $Root "web")
if (-not (Test-Path -LiteralPath "node_modules")) { npm install }
$env:TALAO_BACKEND = "http://127.0.0.1:$Port"
npm run dev
