# Connect this computer's model to the site (site/, on Vercel).
#
#     .\scripts\tunnel.ps1 -Site https://<your-site>.vercel.app -ApiKey <TALAO_API_KEY>
#     .\scripts\tunnel.ps1            # later: the site and key are remembered in data\site.json
#
# Starts a second talão on port 8791 that serves only the API (/v1, with the key; no
# page, no history), opens a Cloudflare quick tunnel to it, and tells the site the
# tunnel's address. The address changes every time, so the site is told every time.
# Leave this window open; Ctrl+C disconnects. llama-server must be running (pick a
# model in the local page, http://127.0.0.1:8790, or scripts\start_llama_server.ps1).
#
# Needs cloudflared: winget install --id Cloudflare.cloudflared
param(
    [string]$Site = "",
    # The same value as TALAO_API_KEY in the site's environment variables.
    [string]$ApiKey = "",
    [int]$Port = 8791,
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Saved = Join-Path $Root "data\site.json"  # data\ is not committed

if ((-not $Site -or -not $ApiKey) -and (Test-Path -LiteralPath $Saved)) {
    $remembered = Get-Content -LiteralPath $Saved -Raw | ConvertFrom-Json
    if (-not $Site) { $Site = $remembered.site }
    if (-not $ApiKey) { $ApiKey = $remembered.api_key }
}
if (-not $Site -or -not $ApiKey) {
    throw "Usage: .\scripts\tunnel.ps1 -Site https://<your-site> -ApiKey <the site's TALAO_API_KEY>"
}
$Site = $Site.TrimEnd("/")
New-Item -ItemType Directory -Force -Path (Split-Path $Saved) | Out-Null
[ordered]@{ site = $Site; api_key = $ApiKey } | ConvertTo-Json | Set-Content -LiteralPath $Saved -Encoding utf8

$Cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $Cloudflared) { throw "cloudflared is not installed. Install it with: winget install --id Cloudflare.cloudflared (then open a new window)" }
if (-not $Python) { $Python = if ($env:TALAO_PYTHON) { $env:TALAO_PYTHON } else { Join-Path $Root ".venv\Scripts\python.exe" } }
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found at $Python; see README.md (Setup)" }

function Test-Health {
    try { return (Invoke-RestMethod "http://127.0.0.1:$Port/v1/health" -TimeoutSec 2).status -eq "ok" } catch { return $false }
}

$app = $null
$tunnel = $null
try {
    $env:TALAO_API_KEY = $ApiKey
    $env:PYTHONIOENCODING = "utf-8"
    Write-Host "Starting the API (only /v1) on port $Port..."
    $app = Start-Process -FilePath $Python -ArgumentList @("app\server.py", "--port", "$Port", "--api-only") `
        -WorkingDirectory $Root -NoNewWindow -PassThru
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Health)) {
        if ($app.HasExited) { throw "The API did not start (exit code $($app.ExitCode)); is port $Port in use?" }
        if ((Get-Date) -gt $deadline) { throw "The API did not answer on port $Port." }
        Start-Sleep -Milliseconds 500
    }

    while ($true) {
        $log = Join-Path $env:TEMP "talao-tunnel-$Port.log"
        Remove-Item -LiteralPath $log -ErrorAction SilentlyContinue
        Write-Host "Opening the tunnel..."
        $tunnel = Start-Process -FilePath $Cloudflared -ArgumentList @("tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:$Port") `
            -RedirectStandardError $log -NoNewWindow -PassThru
        $url = $null
        $deadline = (Get-Date).AddSeconds(60)
        while (-not $url -and -not $tunnel.HasExited -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 500
            if (Test-Path -LiteralPath $log) {
                $found = Select-String -LiteralPath $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
                if ($found) { $url = $found.Matches[0].Value }
            }
        }
        if (-not $url) {
            Write-Warning "The tunnel did not give an address (see $log). Trying again in 10 s."
            if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force }
            Start-Sleep -Seconds 10
            continue
        }

        $registered = $false
        for ($try = 1; $try -le 5 -and -not $registered; $try++) {
            try {
                Invoke-RestMethod -Method Post -Uri "$Site/api/model/register" -TimeoutSec 20 `
                    -Headers @{ Authorization = "Bearer $ApiKey" } -ContentType "application/json" `
                    -Body (@{ url = $url } | ConvertTo-Json) | Out-Null
                $registered = $true
            } catch {
                Write-Warning "The site did not take the address ($($_.Exception.Message)); trying again."
                Start-Sleep -Seconds (3 * $try)
            }
        }
        if (-not $registered) { throw "Could not tell $Site where the model is. Is TALAO_API_KEY the same on both sides?" }
        Write-Host ""
        Write-Host "Connected: $Site reads invoices on this computer (through $url)."
        Write-Host "Leave this window open; Ctrl+C disconnects."

        $tunnel.WaitForExit()
        Write-Warning "The tunnel closed; opening a new one in 5 s."
        Start-Sleep -Seconds 5
    }
} finally {
    foreach ($process in @($tunnel, $app)) {
        if ($process -and -not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
    }
}
