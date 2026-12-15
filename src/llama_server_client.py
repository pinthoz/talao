"""Generate with a GGUF model served by a local llama.cpp ``llama-server``.

The processor (qwen_processor.ChatProcessor, or the Hugging Face one) still
builds the prompt and decides the image size, so llama.cpp receives the same
chat template, pixels, and visual token budget as the transformers path. Only
the forward passes move to llama.cpp.
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
import urllib.error
import urllib.request
import weakref
from concurrent.futures import Future
from typing import Any

from PIL import Image

from qwen_processor import image_sizer

DEFAULT_SERVER_URL = "http://127.0.0.1:8089"
HF_IMAGE_PLACEHOLDER = "<|vision_start|><|image_pad|><|vision_end|>"
# The quick checks (/health, /props, /slots) answer from llama-server's HTTP
# threads, which wait behind running completions; a short timeout there would
# report a busy, healthy server as down.
CHECK_TIMEOUT = 3.0


class LlamaServerError(RuntimeError):
    pass


class ReadingCancelled(Exception):
    """The reading was given up (its client left, or another part of it failed):
    its remaining calls to llama-server are skipped."""


# Completions this process sends llama-server at once, per server: no more than
# its slots, whatever the number of readings. More would only queue inside
# llama-server, holding the HTTP threads its health checks need.
_slot_lock = threading.Lock()
_free_slots: dict[tuple[str, int], threading.BoundedSemaphore] = {}


def _slots_for(url: str, slots: int) -> threading.BoundedSemaphore:
    with _slot_lock:
        return _free_slots.setdefault((url, slots), threading.BoundedSemaphore(slots))


def _request_json(url: str, body: dict[str, Any] | None = None, timeout: float = 600) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"} if data else {}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise LlamaServerError(f"llama-server returned {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        raise LlamaServerError(
            f"Cannot reach llama-server at {url}. Start it with scripts\\start_llama_server.ps1."
        ) from error


def llama_server_available(url: str = DEFAULT_SERVER_URL, timeout: float = CHECK_TIMEOUT) -> bool:
    try:
        return _request_json(f"{url}/health", timeout=timeout).get("status") == "ok"
    except (LlamaServerError, ValueError, AttributeError):
        return False


def llama_server_model_file(url: str = DEFAULT_SERVER_URL, timeout: float = CHECK_TIMEOUT) -> str | None:
    """Return the file name of the GGUF model the server holds, or None when it cannot be read."""
    try:
        model_path = _request_json(f"{url}/props", timeout=timeout).get("model_path") or ""
    except (LlamaServerError, ValueError, AttributeError):
        return None
    return model_path.replace("\\", "/").rsplit("/", 1)[-1] or None


def llama_server_busy(url: str = DEFAULT_SERVER_URL, timeout: float = CHECK_TIMEOUT) -> bool | None:
    """True when a slot is generating (a reading, maybe from another app behind the
    tunnel), False when all are idle, None when llama-server does not say (not
    running, or started with --no-slots)."""

    try:
        slots = _request_json(f"{url}/slots", timeout=timeout)
    except (LlamaServerError, ValueError):
        return None
    if not isinstance(slots, list):
        return None
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        # Newer builds say is_processing; older ones give a state (0 idle, 1 processing).
        if slot.get("is_processing") or slot.get("state", 0) not in (0, None):
            return True
    return False


def processor_image_size(processor: Any, image: Image.Image, max_pixels: int | None) -> tuple[int, int]:
    """Return the (width, height) the Hugging Face processor would resize this image to.

    Qwen's resize rule as arithmetic (qwen_processor.smart_resize) on the
    processor's patch size, merge size and pixel budget: the same size as
    running the image processor, without its 0.2-0.3 s on a 12 MP photo.
    """

    return image_sizer(processor.image_processor).output_size(image.size, max_pixels)


class Completion(str):
    """The generated text, with how the generation stopped.

    ``hit_token_limit`` is true when llama-server stopped at ``n_predict``
    (``stop_type == "limit"``): the answer is probably cut short.
    """

    stop_type: str
    hit_token_limit: bool
    tokens_predicted: int | None

    def __new__(cls, text: str, *, stop_type: str = "", hit_token_limit: bool = False,
                tokens_predicted: int | None = None) -> "Completion":
        completion = super().__new__(cls, text)
        completion.stop_type = stop_type
        completion.hit_token_limit = hit_token_limit
        completion.tokens_predicted = tokens_predicted
        return completion

    @classmethod
    def from_response(cls, result: dict[str, Any]) -> "Completion":
        stop_type = str(result.get("stop_type") or "")
        return cls(
            str(result.get("content") or ""),
            stop_type=stop_type,
            hit_token_limit=stop_type == "limit" or bool(result.get("stopped_limit")),
            tokens_predicted=result.get("tokens_predicted"),
        )


def hit_token_limit(text: object) -> bool:
    """True when ``text`` is a Completion that stopped at its token budget."""

    return bool(getattr(text, "hit_token_limit", False))


class LlamaServerModel:
    """Stands in for the transformers model in ``predict_qwen3_vl``."""

    # PNGs kept for images still in use: a reading sends the same image (and
    # crops of it) several times at the same size, the fields, the items and
    # some re-reads, and resizing and encoding it takes 50-150 ms each time.
    ENCODED_IMAGES = 8

    def __init__(self, url: str = DEFAULT_SERVER_URL, *, props: dict[str, Any] | None = None, timeout: float = 600):
        self.url = url.rstrip("/")
        self.timeout = timeout
        props = props if props is not None else _request_json(f"{self.url}/props", timeout=30)
        self.media_marker = props["media_marker"]
        self.model_path = props.get("model_path", "")
        # Requests the server decodes at the same time (scripts/start_llama_server.ps1 -Parallel).
        self.slots = max(1, int(props.get("total_slots", 1)))
        self._slots_free = _slots_for(self.url, self.slots)
        self.last_timings: dict[str, Any] = {}
        self._encoded: dict[tuple[int, tuple[int, int]], tuple[weakref.ref, Future]] = {}
        self._encoded_lock = threading.Lock()

    def request_body(self, prompt: str, image_png: bytes, max_new_tokens: int) -> dict[str, Any]:
        if prompt.count(HF_IMAGE_PLACEHOLDER) != 1:
            raise ValueError("The prompt must contain exactly one image")
        return {
            "prompt": {
                "prompt_string": prompt.replace(HF_IMAGE_PLACEHOLDER, self.media_marker),
                "multimodal_data": [base64.b64encode(image_png).decode("ascii")],
            },
            "n_predict": max_new_tokens,
            "samplers": ["top_k"],
            "top_k": 1,
            "temperature": 0,
            "seed": 0,
            "cache_prompt": False,
        }

    def complete(self, body: dict[str, Any], cancel: threading.Event | None = None) -> dict[str, Any]:
        """POST /completion once one of the server's slots is free in this process.

        ``cancel`` set (before or while waiting) raises ReadingCancelled instead.
        """

        while not self._slots_free.acquire(timeout=0.25):
            if cancel is not None and cancel.is_set():
                raise ReadingCancelled()
        try:
            if cancel is not None and cancel.is_set():
                raise ReadingCancelled()
            return _request_json(f"{self.url}/completion", body, timeout=self.timeout)
        finally:
            self._slots_free.release()

    def generate_text_only(self, prompt: str, max_new_tokens: int, *,
                           cancel: threading.Event | None = None) -> Completion:
        """Greedy completion of a prompt without an image (same sampling as ``generate``)."""

        if HF_IMAGE_PLACEHOLDER in prompt:
            raise ValueError("Use generate() for prompts with an image")
        body = {
            "prompt": prompt,
            "n_predict": max_new_tokens,
            "samplers": ["top_k"],
            "top_k": 1,
            "temperature": 0,
            "seed": 0,
            "cache_prompt": False,
        }
        return Completion.from_response(self.complete(body, cancel))

    def encoded_image(self, image: Image.Image, size: tuple[int, int]) -> bytes:
        """``image`` resized to ``size`` as PNG, encoded once while the image lives.

        Keyed by the image object (checked through a weak reference, so a
        new image that reuses an old one's id is not mistaken for it) and
        the size. Two threads asking for the same PNG at once share one
        encoding.
        """

        key = (id(image), tuple(size))
        with self._encoded_lock:
            entry = self._encoded.get(key)
            owner = entry is None or entry[0]() is not image
            if owner:
                for stale in [k for k, (ref, _) in self._encoded.items() if ref() is None]:
                    del self._encoded[stale]
                while len(self._encoded) >= self.ENCODED_IMAGES:
                    del self._encoded[next(iter(self._encoded))]
                entry = (weakref.ref(image), Future())
                self._encoded[key] = entry
        future = entry[1]
        if owner:
            try:
                rgb = image if image.mode == "RGB" else image.convert("RGB")
                resized = rgb if rgb.size == tuple(size) else rgb.resize(size, Image.BICUBIC)
                buffer = io.BytesIO()
                # Lossless either way; level 1 encodes about 3x faster than the default.
                resized.save(buffer, format="PNG", compress_level=1)
                future.set_result(buffer.getvalue())
            except BaseException as error:
                future.set_exception(error)
                with self._encoded_lock:
                    self._encoded.pop(key, None)
                raise
        return future.result()

    def generate(self, processor: Any, prompt: str, image: Image.Image, max_new_tokens: int,
                 *, max_pixels: int | None = None, cancel: threading.Event | None = None) -> Completion:
        """Greedy completion of ``prompt`` with ``image`` at most ``max_pixels`` (the processor's budget if None).

        The budget is an argument, not processor state, so one processor
        serves every slot at once.
        """

        size = processor_image_size(processor, image, max_pixels)
        image_png = self.encoded_image(image, size)
        started = time.perf_counter()
        result = self.complete(self.request_body(prompt, image_png, max_new_tokens), cancel)
        self.last_timings = {
            **result.get("timings", {}),
            "request_seconds": time.perf_counter() - started,
            "image_size": list(size),
        }
        return Completion.from_response(result)
