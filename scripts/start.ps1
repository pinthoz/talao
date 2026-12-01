# Start talão at http://127.0.0.1:8790. If no model is being served, pick one
# in the page and it starts llama-server by itself.
param(
    [int]$Port = 8790,
    # 0.0.0.0 opens it to the local network (a phone on the same Wi-Fi);
    # only this computer can switch models.
    [string]$HostName = "127.0.0.1",
    # Python with requirements.txt installed; .venv by default.
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
if (-not $Python) { $Python = if ($env:TALAO_PYTHON) { $env:TALAO_PYTHON } else { Join-Path $Root ".venv\Scripts\python.exe" } }
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found at $Python; see README.md (Setup)" }
$env:PYTHONIOENCODING = "utf-8"
& $Python app\server.py --host $HostName --port $Port
