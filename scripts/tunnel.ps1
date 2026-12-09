# Connect this computer's model to the site (site/, on Vercel).
#
#     $env:TALAO_API_KEY = "<the site's TALAO_API_KEY>"   # or leave it unset and type it when asked
#     .\scripts\tunnel.ps1 -Site https://<your-site>.vercel.app
#     .\scripts\tunnel.ps1            # later: the site and key are remembered in data\site.json
#
# Starts a second talão on port 8791 that serves only the API (/v1, with the key; no
# page, no history, and it never starts or switches a model), opens a Cloudflare
# quick tunnel to it, and tells the site the tunnel's address. The address changes
# every time, so the site is told every time. Leave this window open; Ctrl+C
# disconnects.
#
# The model: when the main app (port 8790) is not running, this opens
# scripts\start.ps1 in a window of its own (the app and the model used last, or
# -Model <id>) and waits for the model before opening the tunnel. That window, and
# llama-server's, stay open after this one closes; close them to stop the model.
# -NoApp skips this (llama-server started some other way).
#
# The key: $env:TALAO_API_KEY, else the one remembered in data\site.json (encrypted
# for this Windows user), else it is asked for. -ApiKey still works but lands in the
# shell's history; avoid it. $env:TALAO_REGISTER_KEY (optional) is a separate key for
# telling the site the tunnel's address (the site's TALAO_REGISTER_KEY); without it
# the API key is used for that too.
#
# Needs cloudflared: winget install --id Cloudflare.cloudflared
param(
    [string]$Site = "",
    # Deprecated: kept in PowerShell's history. Use $env:TALAO_API_KEY or the prompt.
    [string]$ApiKey = "",
    [int]$Port = 8791,
    [string]$Python = "",
    # The main app (scripts\start.ps1): started here when it is not running.
    [int]$AppPort = 8790,
    # The model start.ps1 serves: auto (the one used last), or a model id.
    [string]$Model = "auto",
    # Do not start the main app (llama-server is started some other way).
    [switch]$NoApp
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Saved = Join-Path $Root "data\site.json"  # data\ is not committed

function ConvertTo-Plain([System.Security.SecureString]$Secure) {
    return [System.Net.NetworkCredential]::new("", $Secure).Password
}

if ($ApiKey) {
    Write-Warning "-ApiKey is kept in PowerShell's history (PSReadLine). Next time set `$env:TALAO_API_KEY or let the script ask."
} elseif ($env:TALAO_API_KEY) {
    $ApiKey = $env:TALAO_API_KEY
}
$remembered = $null
if (Test-Path -LiteralPath $Saved) {
    $remembered = Get-Content -LiteralPath $Saved -Raw | ConvertFrom-Json
    if (-not $Site) { $Site = $remembered.site }
    if (-not $ApiKey -and $remembered.api_key_protected) {
        try { $ApiKey = ConvertTo-Plain (ConvertTo-SecureString $remembered.api_key_protected) }
        catch { Write-Warning "The remembered key could not be read (another Windows user?); type it again." }
    }
    if (-not $ApiKey -and $remembered.api_key) { $ApiKey = $remembered.api_key }  # saved by an older version
}
if (-not $Site) {
    throw "Usage: .\scripts\tunnel.ps1 -Site https://<your-site>  (with `$env:TALAO_API_KEY set, or type the key when asked)"
}
if (-not $ApiKey) {
    $ApiKey = ConvertTo-Plain (Read-Host "The site's TALAO_API_KEY" -AsSecureString)
    if (-not $ApiKey) { throw "No API key: set `$env:TALAO_API_KEY or type it when asked." }
}
$RegisterKey = if ($env:TALAO_REGISTER_KEY) { $env:TALAO_REGISTER_KEY } else { $ApiKey }
$Site = $Site.TrimEnd("/")
New-Item -ItemType Directory -Force -Path (Split-Path $Saved) | Out-Null
# The key is kept encrypted for this Windows user (DPAPI), never in plain text.
$protected = ConvertFrom-SecureString (ConvertTo-SecureString $ApiKey -AsPlainText -Force)
[ordered]@{ site = $Site; api_key_protected = $protected } | ConvertTo-Json | Set-Content -LiteralPath $Saved -Encoding utf8

$Cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $Cloudflared) { throw "cloudflared is not installed. Install it with: winget install --id Cloudflare.cloudflared (then open a new window)" }
if (-not $Python) { $Python = if ($env:TALAO_PYTHON) { $env:TALAO_PYTHON } else { Join-Path $Root ".venv\Scripts\python.exe" } }
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found at $Python; see README.md (Setup)" }

function Test-Health {
    try { return (Invoke-RestMethod "http://127.0.0.1:$Port/v1/health" -TimeoutSec 2).status -eq "ok" } catch { return $false }
}

# The main app's state: $null when it is not running, else its /api/status.
function Get-AppStatus {
    try { return Invoke-RestMethod "http://127.0.0.1:$AppPort/api/status" -TimeoutSec 2 } catch { return $null }
}

# The app and the model: the site can only read while llama-server is serving one.
if (-not $NoApp) {
    $status = Get-AppStatus
    if (-not $status) {
        Write-Host "The app is not running: opening scripts\start.ps1 (model: $Model) in its own window..."
        Start-Process powershell -WorkingDirectory $Root `
            -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $Root "scripts\start.ps1"), "-Model", $Model) | Out-Null
    }
    if (-not ($status -and $status.server_running -and -not $status.switching)) {
        Write-Host "Waiting for the model to load (up to 4 min)..."
        $deadline = (Get-Date).AddMinutes(4)
        do {
            Start-Sleep -Seconds 3
            $status = Get-AppStatus
        } until (($status -and $status.server_running -and -not $status.switching) -or (Get-Date) -gt $deadline)
        if ($status -and $status.server_running) {
            Write-Host "Model ready: $($status.served)."
        } else {
            Write-Warning "The model is not ready yet (see the start.ps1 window). Connecting anyway; the site shows it once it is."
        }
    }
}

$app = $null
$tunnel = $null
try {
    # The child process reads the key from its environment, not its command line.
    $env:TALAO_API_KEY = $ApiKey
    $env:PYTHONIOENCODING = "utf-8"
    Write-Host "Starting the API (only /v1) on port $Port..."
    # --model none: the main app (port 8790) owns llama-server; this one never starts or switches it.
    $app = Start-Process -FilePath $Python -ArgumentList @("app\server.py", "--port", "$Port", "--api-only", "--model", "none") `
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
                    -Headers @{ Authorization = "Bearer $RegisterKey" } -ContentType "application/json" `
                    -Body (@{ url = $url } | ConvertTo-Json) | Out-Null
                $registered = $true
            } catch {
                Write-Warning "The site did not take the address ($($_.Exception.Message)); trying again."
                Start-Sleep -Seconds (3 * $try)
            }
        }
        if (-not $registered) {
            $which = if ($env:TALAO_REGISTER_KEY) { "TALAO_REGISTER_KEY" } else { "TALAO_API_KEY" }
            throw "Could not tell $Site where the model is. Is $which the same on both sides?"
        }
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
