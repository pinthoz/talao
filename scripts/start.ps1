# Start everything: talão at http://127.0.0.1:8790 (the page, the API at /v1, docs at
# /docs) and the model. When no model is being served, the one used last (V21 the
# first time) starts in llama-server's own window; switch models in the page.
#   .\scripts\start.ps1                  # the app and the model used last
#   .\scripts\start.ps1 -Model v23b2     # a given model
#   .\scripts\start.ps1 -Model none      # the app only
param(
    [int]$Port = 8790,
    # 0.0.0.0 opens it to the local network (a phone, or other apps on other
    # computers); only this computer can switch models.
    [string]$HostName = "127.0.0.1",
    # Python with requirements.txt installed; .venv by default.
    [string]$Python = "",
    # Require this key on the API (Authorization: Bearer <key> or X-API-Key).
    [string]$ApiKey = "",
    # Web origins allowed to call the API from a browser, e.g. "http://localhost:3000" or "*".
    [string]$CorsOrigins = "",
    # Build the page (web/, React) again even if web/dist exists.
    [switch]$Build,
    # The model to serve when none is: auto (the one used last), a model id, or none.
    [string]$Model = "auto"
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root

# The page is a React app; FastAPI serves its build (web/dist). Build it when it
# is missing (or with -Build); the API works without it.
$Dist = Join-Path $Root "web\dist\index.html"
if ($Build -or -not (Test-Path -LiteralPath $Dist)) {
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location (Join-Path $Root "web")
        try {
            if (-not (Test-Path -LiteralPath "node_modules")) { npm install; if ($LASTEXITCODE) { throw "npm install failed" } }
            npm run build; if ($LASTEXITCODE) { throw "npm run build failed" }
        } finally { Pop-Location }
    } else {
        Write-Warning "The page is not built and Node.js (npm) is not installed: install Node, or run 'npm run build' in web/. The API still works."
    }
}
if (-not $Python) { $Python = if ($env:TALAO_PYTHON) { $env:TALAO_PYTHON } else { Join-Path $Root ".venv\Scripts\python.exe" } }
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found at $Python; see README.md (Setup)" }
if ($ApiKey) { $env:TALAO_API_KEY = $ApiKey }
if ($CorsOrigins) { $env:TALAO_CORS_ORIGINS = $CorsOrigins }
if ($HostName -ne "127.0.0.1" -and -not $env:TALAO_API_KEY) {
    Write-Warning "The API is open to the network without a key; consider -ApiKey."
}
$env:PYTHONIOENCODING = "utf-8"
& $Python app\server.py --host $HostName --port $Port --model $Model
