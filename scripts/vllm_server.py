"""Serve a talão model with vLLM instead of llama-server (optional, Linux/WSL2).

The app talks to llama-server through /health, /props and /completion; this
answers the same three routes, so the app works unchanged while vLLM decodes.
Start it instead of llama-server, on the same port (WSL2 forwards it to Windows).
Like llama-server it has no authentication, so it listens on 127.0.0.1 only;
--host 0.0.0.0 opens it to the network (only on a network you trust).

Measured on an RTX 2060 (6 GB, Windows + WSL2), V23b2, 16 photos with items:
vLLM 4-bit (GPTQ W4A16) 7.5 s/photo one by one and 5.4 s/photo four at a time,
the same accuracy as the Q6 GGUF (0.866 priority score, 81 test invoices); but
llama-server with 4 slots reads four at a time in 5.2 s/photo. So llama.cpp
stays the default; vLLM pays off on a GPU with room for a larger batch.

Setup (Linux/WSL2, NVIDIA driver with CUDA):
  1. uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python vllm
  2. In sm-fine-tuning: merge the adapter in fp16 (scripts/merge_lora_adapter.py),
     build a calibration set (scripts/build_quant_calibration.py), then quantize
     with llm-compressor in its own venv (scripts/quantize_w4a16.py). vLLM 0.34
     has no bitsandbytes; on Turing (RTX 20xx) 4-bit means GPTQ/compressed-tensors.
  3. Serve it under the file name of the app's GGUF, which picks the processor
     (models/<id>/processor) by it:

    python vllm_server.py --model models/v23b2-w4a16 --name v23b2-q6_k.gguf --kv-cache-gb 1 --gpu-memory 0.8

On a 6 GB card: weights 3.5 GB, 1 GB of KV cache (~7,000 tokens, 4 requests),
and --gpu-memory below the free memory (Windows keeps ~1 GB of the GPU).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import io
import time
import uuid
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from PIL import Image
from vllm import AsyncEngineArgs, AsyncLLMEngine, SamplingParams

# What llama-server puts where the image goes, and what Qwen3-VL expects there.
MEDIA_MARKER = "<__media__>"
IMAGE_PLACEHOLDER = "<|vision_start|><|image_pad|><|vision_end|>"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True, help="Folder of the (quantized) Hugging Face model")
    parser.add_argument("--name", required=True,
                        help="File name reported in /props; the app picks the model by it (e.g. v23b2-q6_k.gguf)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="127.0.0.1 (this computer, and Windows through WSL2's localhost forwarding); "
                             "0.0.0.0 opens it to the network, with no authentication")
    parser.add_argument("--port", type=int, default=8089)
    parser.add_argument("--slots", type=int, default=4, help="Requests decoded at the same time")
    parser.add_argument("--max-model-len", type=int, default=4096)
    parser.add_argument("--max-pixels", type=int, default=1003520, help="As the app's MAX_PIXELS")
    parser.add_argument("--gpu-memory", type=float, default=0.88, help="Share of the GPU vLLM may take")
    # On a 6 GB card the share above miscounts (Windows holds ~1 GB of it); a
    # fixed KV cache size is what works: 1 GB is ~7,000 tokens, 4 invoices at once.
    parser.add_argument("--kv-cache-gb", type=float, default=None, help="KV cache size, instead of --gpu-memory")
    parser.add_argument("--quantization", default=None, help="Only if vLLM cannot tell it from the model's config")
    parser.add_argument("--eager", action="store_true", help="No CUDA graphs: less memory, slower decoding")
    return parser.parse_args()


def build_engine(args: argparse.Namespace) -> AsyncLLMEngine:
    engine_args = AsyncEngineArgs(
        model=args.model,
        dtype="float16",  # the RTX 20xx (Turing) has no bfloat16
        quantization=args.quantization,
        max_model_len=args.max_model_len,
        max_num_seqs=args.slots,
        gpu_memory_utilization=args.gpu_memory,
        kv_cache_memory_bytes=int(args.kv_cache_gb * 1024**3) if args.kv_cache_gb else None,
        limit_mm_per_prompt={"image": 1, "video": 0},
        # The client sends the image already at the size the HF processor picks;
        # the same limit here keeps it as it is.
        mm_processor_kwargs={"max_pixels": args.max_pixels},
        enforce_eager=args.eager,
        enable_prefix_caching=False,
        seed=0,
    )
    return AsyncLLMEngine.from_engine_args(engine_args)


def decode_image(data: str) -> Image.Image:
    """Base64 -> RGB image; slow for a large photo, so it runs in a worker thread."""
    with Image.open(io.BytesIO(base64.b64decode(data))) as image:
        return image.convert("RGB")


def create_app(args: argparse.Namespace) -> FastAPI:
    app = FastAPI(title="vLLM as llama-server")
    state: dict[str, Any] = {"engine": None}

    @app.on_event("startup")
    async def start() -> None:
        state["engine"] = build_engine(args)

    @app.get("/health")
    async def health() -> dict[str, str]:
        if state["engine"] is None:
            raise HTTPException(503, "loading")
        return {"status": "ok"}

    @app.get("/props")
    async def props() -> dict[str, Any]:
        return {"model_path": args.name, "media_marker": MEDIA_MARKER, "total_slots": args.slots,
                "backend": "vllm"}

    @app.post("/completion")
    async def completion(body: dict[str, Any]) -> dict[str, Any]:
        engine = state["engine"]
        if engine is None:
            raise HTTPException(503, "loading")
        prompt = body.get("prompt")
        request: dict[str, Any]
        if isinstance(prompt, dict):  # text with one image, as LlamaServerModel.generate sends it
            text = prompt["prompt_string"].replace(MEDIA_MARKER, IMAGE_PLACEHOLDER)
            encoded = prompt.get("multimodal_data", [])
            if len(encoded) != 1 or text.count(IMAGE_PLACEHOLDER) != 1:
                raise HTTPException(400, "expected one image and one media marker")
            try:  # off the event loop: the other requests keep streaming meanwhile
                image = await asyncio.to_thread(decode_image, encoded[0])
            except (binascii.Error, ValueError, OSError, Image.DecompressionBombError) as error:
                raise HTTPException(400, f"the image could not be read: {error}") from error
            request = {"prompt": text, "multi_modal_data": {"image": image}}
        elif isinstance(prompt, str):
            request = {"prompt": prompt}
        else:
            raise HTTPException(400, "prompt must be a string or {prompt_string, multimodal_data}")
        # Greedy, as the client asks llama-server (top_k 1, temperature 0).
        sampling = SamplingParams(temperature=0.0, max_tokens=int(body.get("n_predict", 256)))
        started = time.perf_counter()
        final = None
        async for output in engine.generate(request, sampling, request_id=uuid.uuid4().hex):
            final = output
        seconds = time.perf_counter() - started
        completion_output = final.outputs[0] if final and final.outputs else None
        tokens = len(completion_output.token_ids) if completion_output else 0
        return {
            "content": completion_output.text if completion_output else "",
            "tokens_predicted": tokens,
            "tokens_evaluated": len(final.prompt_token_ids or []) if final else 0,
            "timings": {"total_ms": seconds * 1000, "predicted_n": tokens},
        }

    return app


def main() -> None:
    args = parse_args()
    uvicorn.run(create_app(args), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
