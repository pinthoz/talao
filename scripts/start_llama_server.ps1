# Serve a talão GGUF model with llama.cpp on 127.0.0.1, port 8089 (-Port to change
# it). The app starts it by itself when you pick a model; run it by hand to start
# with another one:
#   .\scripts\start_llama_server.ps1 -Model models\v23b2\v23b2-q6_k.gguf -Mmproj models\v23b2\v23b2-mmproj-f16.gguf
#   .\scripts\start_llama_server.ps1 -Port 8090   # then start the app with --llama-server-url http://127.0.0.1:8090
# Keep this window open; close it (or Ctrl+C) to free the GPU.
param(
    [string]$Model = "models\v21\v21-q6_k.gguf",
    [string]$Mmproj = "models\v21\v21-mmproj-f16.gguf",
    # The port llama-server listens on; the app's --llama-server-url must match.
    [ValidateRange(1, 65535)][int]$Port = 8089,
    # Requests decoded at the same time (generation is limited by memory
    # bandwidth, not compute). A reading uses two (fields and items), so 4 lets
    # the batch read two photos at once. V23b2 Q6 on an RTX 2060, 16 photos with
    # items: 4 at a time 5.2 s/photo vs 6.6 with 2 slots (7.3 one by one); a
    # photo alone is ~0.9 s slower with 4 (8.2 vs 7.3 s). Still fits 6 GB.
    [ValidateRange(1, 4)][int]$Parallel = 4,
    # 1024 image tokens (32x32 pixels each) cover the 1003520-pixel budget.
    [ValidateRange(256, 4096)][int]$ImageMaxTokens = 1024,
    [string]$LlamaCpp = "models\llama_cpp"
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
$Server = Join-Path $LlamaCpp "bin\llama-server.exe"
if (-not (Test-Path -LiteralPath $Server)) { throw "llama-server not found in $LlamaCpp; see README.md (Models)" }
foreach ($Path in @($Model, $Mmproj)) {
    if (-not (Test-Path -LiteralPath $Path)) { throw "Missing $Path; see README.md (Models)" }
}
# One request needs at most about 1800 tokens (1024 image tokens, the prompt,
# and 256 new tokens). The slots share one unified f16 cache.
$Context = 4096 + 2048 * ($Parallel - 1) + [Math]::Max(0, $ImageMaxTokens - 1024)
# The client sends images already resized by the Hugging Face processor, so
# llama.cpp does not resize them as long as they fit $ImageMaxTokens.
& $Server -m $Model --mmproj $Mmproj -ngl 99 -c $Context -np $Parallel --kv-unified `
    --image-min-tokens 49 --image-max-tokens $ImageMaxTokens --host 127.0.0.1 --port $Port
