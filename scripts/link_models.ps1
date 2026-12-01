# Fill models/ from the training repo's artifacts (sm-fine-tuning), as hard
# links: no extra disk space, and the files stay even if the source is deleted.
# Falls back to copying when the two folders are on different drives (or with -Copy).
#   .\scripts\link_models.ps1                              # ..\sm-fine-tuning\artifacts
#   .\scripts\link_models.ps1 -Source D:\models\artifacts -Copy
param(
    [string]$Source = (Join-Path $PSScriptRoot "..\..\sm-fine-tuning\artifacts"),
    [switch]$Copy
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Models = Join-Path $Root "models"
$Source = (Resolve-Path $Source).Path

# id -> (adapter folder, GGUF folder) in the training repo
$Catalog = [ordered]@{
    "v21"   = @("qwen3_vl_4b_clean_v21_label_conventions_sagemaker", "qwen3_vl_4b_clean_v21_gguf")
    "v23b2" = @("qwen3_vl_4b_v23b2_items_sagemaker", "qwen3_vl_4b_v23b2_gguf")
    "v23b"  = @("qwen3_vl_4b_v23b_vision_manualx3_sagemaker", "qwen3_vl_4b_v23b_gguf")
    "v23a"  = @("qwen3_vl_4b_v23a_base_sagemaker", "qwen3_vl_4b_v23a_gguf")
    "v22"   = @("qwen3_vl_4b_clean_v22_invoice_series_sagemaker", "qwen3_vl_4b_clean_v22_gguf")
}
# What the app reads from an adapter: its config, the tokenizer and the image processor.
$ProcessorFiles = @("adapter_config.json", "preprocessor_config.json", "video_preprocessor_config.json",
    "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "added_tokens.json",
    "special_tokens_map.json", "chat_template.jinja")

$script:Linked = 0; $script:Copied = 0; $script:Kept = 0
function Add-ModelFile([string]$From, [string]$To) {
    if (Test-Path -LiteralPath $To) { $script:Kept++; return }
    New-Item -ItemType Directory -Force (Split-Path $To) | Out-Null
    if (-not $Copy) {
        try { New-Item -ItemType HardLink -Path $To -Target $From | Out-Null; $script:Linked++; return }
        catch { Write-Host "  hard link failed, copying: $(Split-Path $To -Leaf)" }
    }
    Copy-Item -LiteralPath $From -Destination $To; $script:Copied++
}

foreach ($Id in $Catalog.Keys) {
    $Adapter = Join-Path $Source "$($Catalog[$Id][0])\model"
    $Gguf = Join-Path $Source $Catalog[$Id][1]
    $Needed = @((Join-Path $Gguf "$Id-q6_k.gguf"), (Join-Path $Gguf "$Id-mmproj-f16.gguf")) +
        ($ProcessorFiles | ForEach-Object { Join-Path $Adapter $_ })
    $Missing = $Needed | Where-Object { -not (Test-Path -LiteralPath $_) }
    if ($Missing) { Write-Host "skip $Id (missing $(@($Missing).Count) files, e.g. $(@($Missing)[0]))"; continue }
    Add-ModelFile (Join-Path $Gguf "$Id-q6_k.gguf") (Join-Path $Models "$Id\$Id-q6_k.gguf")
    Add-ModelFile (Join-Path $Gguf "$Id-mmproj-f16.gguf") (Join-Path $Models "$Id\$Id-mmproj-f16.gguf")
    foreach ($Name in $ProcessorFiles) { Add-ModelFile (Join-Path $Adapter $Name) (Join-Path $Models "$Id\processor\$Name") }
    Write-Host "model $Id ready"
}

$Orientation = Join-Path $Source "orientation\PP-LCNet_x1_0_doc_ori_onnx"
if (Test-Path -LiteralPath (Join-Path $Orientation "inference.onnx")) {
    foreach ($Name in @("inference.onnx", "inference.yml")) {
        Add-ModelFile (Join-Path $Orientation $Name) (Join-Path $Models "orientation\PP-LCNet_x1_0_doc_ori_onnx\$Name")
    }
    Write-Host "orientation classifier ready"
} else { Write-Host "skip the orientation classifier (see README.md to download it)" }

$LlamaBin = Join-Path $Source "llama_cpp\bin"
if (Test-Path -LiteralPath (Join-Path $LlamaBin "llama-server.exe")) {
    Get-ChildItem -LiteralPath $LlamaBin -File | ForEach-Object {
        Add-ModelFile $_.FullName (Join-Path $Models "llama_cpp\bin\$($_.Name)")
    }
    Write-Host "llama.cpp ready"
} else { Write-Host "skip llama.cpp (not found in $LlamaBin)" }

Write-Host "linked $script:Linked, copied $script:Copied, already there $script:Kept"
