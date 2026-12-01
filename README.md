# talão

A small local web app that reads Portuguese invoices and receipts from a photo:
company, tax IDs, date, invoice number, total, VAT and the purchased items with
a category each. Everything runs on this computer, with a fine-tuned
Qwen3-VL-4B served by llama.cpp; nothing is sent anywhere.

<p align="center"><img src="app/static/logo.png" width="96" alt=""></p>

- Drop, paste or photograph an invoice; the result comes out of a printer as a
  receipt, with a stamp when the items add up to the total.
- Fields can be corrected in place and exported as JSON or CSV. The last 24
  readings stay in the browser's local storage; nothing is written to disk.
- Landscape photos are turned upright by a small orientation classifier
  (PaddleOCR's PP-LCNet_x1_0_doc_ori, about 30 ms on the CPU). When it is unsure,
  the invoice model reads both turns and keeps the more plausible one.
- The model menu shows the model llama-server is serving and switches it.

The models were trained in the `sm-fine-tuning` repository, which holds the
training data, the evaluations and the model history.

## Layout

| Path | Contents |
|---|---|
| `app/server.py` | The web server (Python standard library) and the reading pipeline |
| `app/static/` | The page: `index.html`, `app.css`, `app.js`, logo and icons |
| `src/` | Inference modules from `sm-fine-tuning` (prompt, re-reads, items, orientation) |
| `config/` | Company names, aliases and the tax ID registry used by the re-reads |
| `scripts/` | `start.ps1`, `start_llama_server.ps1`, `link_models.ps1` |
| `tests/` | Unit tests (`python -m unittest discover -s tests`) |
| `design/` | The logo's source image |
| `models/` | Models and llama.cpp; not committed |

## Setup (Windows PowerShell)

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## Models

`models/` is not committed (about 4 GB per model). Its layout:

```
models/
  llama_cpp/bin/llama-server.exe   (and its DLLs; a CUDA build of llama.cpp)
  orientation/PP-LCNet_x1_0_doc_ori_onnx/inference.onnx
  v21/v21-q6_k.gguf
  v21/v21-mmproj-f16.gguf
  v21/processor/                   (adapter_config.json, tokenizer and image processor files)
  v23b2/ ...  v23b/ ...  v23a/ ...  v22/ ...
```

With `sm-fine-tuning` next to this folder, one command fills it with hard links
(no extra disk space; it copies when the folders are on different drives):

```powershell
.\scripts\link_models.ps1                     # or -Source <path to sm-fine-tuning\artifacts>
```

The orientation classifier can also be downloaded on its own (Apache-2.0):

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import hf_hub_download; hf_hub_download('PaddlePaddle/PP-LCNet_x1_0_doc_ori_onnx', 'inference.onnx', revision='7330ab7039123e46af2dc03154b9969aa412c61d', local_dir='models/orientation/PP-LCNet_x1_0_doc_ori_onnx')"
```

`TALAO_MODELS` points the app at another models folder.

## Run

```powershell
.\scripts\start.ps1                           # http://127.0.0.1:8790
```

If no model is being served, choose one in the page's model menu: the app
starts llama-server in its own window (port 8089; about 10 s). To start it by
hand: `.\scripts\start_llama_server.ps1` (V21 by default).
`.\scripts\start.ps1 -HostName 0.0.0.0` opens the app to a phone on the same
network; only the computer running it can switch models.

| Model | Notes |
|---|---|
| V21 | the deployed model: the most reliable fields |
| V23b2 | best item lines; sometimes computes VAT that the receipt does not print |
| V23b | best on the phone-photo holdout; weaker item lines |
| V23a, V22 | experiments |
