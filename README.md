# talão

A small local web app that reads Portuguese invoices and receipts from a photo:
company, tax IDs, date, invoice number, total, VAT and the purchased items with
a category each. Everything runs on this computer, with a fine-tuned
Qwen3-VL-4B served by llama.cpp; nothing is sent anywhere.

<p align="center"><img src="web/public/logo.png" width="96" alt=""></p>

- Drop, paste or photograph an invoice; the result comes out of a printer as a
  receipt, with a stamp when the items add up to the total.
- Fields can be corrected in place and exported as JSON or CSV. Every reading
  and its photo are kept in the history, a SQLite file on this computer
  (`data/talao.db`).
- Landscape photos are turned upright by a small orientation classifier
  (PaddleOCR's PP-LCNet_x1_0_doc_ori, about 30 ms on the CPU). When it is unsure,
  the invoice model reads both turns and keeps the more plausible one.
- The model menu shows the model llama-server is serving and switches it.
- Views: **ler** (one invoice), **histórico** (every reading kept on this
  computer, with its photo: search (seller, tax IDs, invoice number, items,
  file name, category; accents and case do not matter), filter by category and
  dates, open, correct, delete, export CSV), **despesas** (spending for a period: total, VAT, by
  category, by month or year, by shop; every bar opens the matching history),
  **lote** (many photos, read four at a time into the history) and
  **definições** (reading options, the model, your data, the API).
- Speed: the purchased items are read at the same time as the fields, on
  another of llama-server's four slots, and categorised once the company is known. The
  company is re-read only when it came back empty or looks like an address
  (`TALAO_COMPANY_REREAD=aggressive` also re-reads names outside the training
  lexicon: a little more accurate, about 4.5 s slower on most receipts). A
  14-item receipt takes about 12 s instead of 20 s.

The models were trained in the `sm-fine-tuning` repository, which holds the
training data, the evaluations and the model history.

## Layout

| Path | Contents |
|---|---|
| `app/server.py` | The web server: FastAPI on uvicorn (the page, its `/api` calls, the `/v1` API) |
| `app/engine.py` | The reading: orientation, fields and items on llama-server, model switching |
| `app/api_v1.py` | The public API's request parsing, response models (Pydantic) and error codes |
| `web/` | The page: React + TypeScript (Vite). `src/components/read/` is the reading view, `src/context/` the state shared by views (settings, model server, archive), `src/lib/` API calls, sounds, images, exports; `npm run build` writes `web/dist`, which FastAPI serves |
| `site/` | The same views online (Next.js for Vercel), with accounts and a Postgres history per account; the model stays on this computer, reached through a tunnel. See `site/README.md` |
| `clients/python/` | A one-file Python client for the API |
| `src/` | Inference modules from `sm-fine-tuning` (prompt, re-reads, items, orientation) |
| `config/` | Company names, aliases and the tax ID registry used by the re-reads |
| `scripts/` | `start.ps1`, `dev.ps1` (the app and the page's dev server), `tunnel.ps1` (connects the model to `site/`), `start_llama_server.ps1`, `link_models.ps1`, `vllm_server.py` (optional: vLLM in Linux/WSL2 in place of llama-server) |
| `tests/` | Unit tests (`python -m unittest discover -s tests`) |
| `design/` | The logo's source image |
| `models/` | Models and llama.cpp; not committed |
| `app/store.py` | The history: every reading and its photo, in SQLite (`data/talao.db`; `TALAO_DATA` moves it; a history from an older version is upgraded when the app opens it); not committed |

## Setup (Windows PowerShell)

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
cd web; npm install; npm run build; cd ..        # the page (Node.js 18+); start.ps1 does this if it is missing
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
.\scripts\start.ps1                           # everything: the app (http://127.0.0.1:8790) and the model
```

After changing the page, `.\scripts\start.ps1 -Build` builds it again. To
work on it with instant reloads, `.\scripts\dev.ps1` starts the app (in its own
window, if it is not running) and the page's dev server: http://localhost:5173
(also on the local network, at http://<this computer's address>:5173, to try it on a phone)
serves the page from the sources and forwards `/api` and `/v1` to the app on port 8790.

To use talão from anywhere, with accounts, deploy `site/` (see `site/README.md`)
and run `.\scripts\tunnel.ps1 -Site https://<your-site>` here. It serves only the API
(`--api-only`, with a key; it never starts or switches the model itself) through a
Cloudflare tunnel, and tells the site where it is. When the app is not running,
it first opens `start.ps1` in its own window (`-Model <id>` picks the model,
`-NoApp` skips this) and waits for the model. The key
comes from `$env:TALAO_API_KEY` or is asked for (and remembered, encrypted for
your Windows user, in `data\site.json`); `-ApiKey` still works but stays in the
shell's history. `$env:TALAO_REGISTER_KEY`, when set, is used only to tell the
site the tunnel's address.

![How the site reaches the model on this computer: users → site on Vercel (with Neon) → Cloudflare tunnel → this PC (API on 8791, llama-server on 8089, the GPU)](docs/architecture.png)

`start.ps1` also starts the model: when none is being served, the one used last
(V21 the first time) starts in llama-server's own window (port 8089; about 10 s).
`-Model v23b2` picks another, `-Model none` starts the app only. Switch models
in the page's model menu; the next start serves the one you picked. By hand,
`.\scripts\start_llama_server.ps1 -Port 8090` serves on another port; start the
app with `--llama-server-url http://127.0.0.1:8090` to use it.
`.\scripts\start.ps1 -HostName 0.0.0.0` opens the app to a phone on the same
network (at this computer's address or name; the app refuses other host names,
so a web page cannot reach it through DNS rebinding, and `TALAO_ALLOWED_HOSTS`
adds more); only the computer running it can switch models or delete the whole
history.

llama-server runs with 4 slots: a reading takes two (fields and items), and a
batch reads four photos at a time, 5.2 s per photo instead of 8.2 one by one
(RTX 2060). The app lets 12 readings run or wait at once (6 for the API behind
the tunnel, `--api-only`); more are told the model is busy (`TALAO_MAX_READINGS`
changes it). The app never sends llama-server more requests at once than it has
slots, and a reading whose client has left stops before its next request.
vLLM can take its place, in Linux or WSL2: `scripts/vllm_server.py` answers the
same routes on the same port (on 127.0.0.1; setup and measurements in the file).
On a 6 GB card it is no faster than llama.cpp, so it is not the default.

## API

Other apps can use the same reading through a versioned HTTP API:
`POST /v1/extract` with a photo returns the fields, numbers, checks and items as
JSON. The documentation is at `/docs` (in the app's own design, with a "try it"
panel; FastAPI's Swagger UI is at `/docs/swagger`), and the OpenAPI description at
`/v1/openapi.json`. There is a one-file Python client in
`clients/python/talao_client.py`. [docs/API.md](docs/API.md) covers the request
formats, the response, error codes, the API key and CORS, with examples in
curl, Python, JavaScript and C#.

```powershell
curl.exe -F "image=@fatura.jpg" http://127.0.0.1:8790/v1/extract
```

| Model | Notes |
|---|---|
| V21 | the deployed model: the most reliable fields |
| V23b2 | best item lines; sometimes computes VAT that the receipt does not print |
| V23b | best on the phone-photo holdout; weaker item lines |
| V23a, V22 | experiments |
