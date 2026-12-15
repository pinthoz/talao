"""talão's reading engine: the served model, orientation, fields, items, model switching.

No HTTP here: server.py (FastAPI) calls Engine.extract, Engine.status and
Engine.switch. It runs the V21 configuration (prompt v3, receipt focus,
single-pass VAT, the tax ID re-read and a conservative company re-read)
against the local llama-server, plus the purchased items with a category each.

Models live in models/ (see README.md), or wherever TALAO_MODELS points.
"""
from __future__ import annotations

import io
import math
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import os

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = Path(os.environ.get("TALAO_MODELS", ROOT / "models")).resolve()
# The processor files are local; never reach for the Hugging Face Hub.
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: E402

from llama_server_client import (  # noqa: E402
    DEFAULT_SERVER_URL,
    ReadingCancelled,
    llama_server_available,
    llama_server_busy,
    llama_server_model_file,
)

MAX_PIXELS = 1003520
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# What the API promises; PIL would otherwise also parse BMP, TIFF, GIF, PCX, ...
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
# The longest one call to llama-server may take, in seconds: a stuck server
# fails the reading in two minutes (the site itself gives up after 55 s).
READ_TIMEOUT = 120
# How long the server's state (up, and the model it serves) is reused: the page
# polls it, and /v1/health needs no key and is reachable through the tunnel.
STATUS_SECONDS = 3.0
# Below this, a landscape photo's turn is chosen by the invoice model instead.
CLASSIFIER_CONFIDENCE = 0.9
# Company re-read: "conservative" re-reads only empty or address-like names
# (4 of 81 benchmark documents, no score change); "aggressive" also re-reads
# names outside the training lexicon (54 of 81, company 0.753 -> 0.790 on the
# benchmark, but about 4.5 s more each time). talão favours speed.
COMPANY_REREAD = os.environ.get("TALAO_COMPANY_REREAD", "conservative")
# The fields' configuration (V21: prompt v3, receipt focus, single-pass VAT,
# the tax ID re-read and the company re-read of COMPANY_REREAD). The
# orientation probe reads with the same options, so its answer is reused.
FIELD_OPTIONS: dict[str, Any] = dict(
    max_new_tokens=256, iva_single_pass=True, nif_fallback=True, nif_single_valid=True,
    company_fallback=True, company_fallback_policy=COMPANY_REREAD, fallback_batch_size=2,
    postprocess=False, prompt_version="v3", image_focus="receipt",
    primary_max_pixels=MAX_PIXELS, fallback_max_pixels=MAX_PIXELS,
)
# Larger photos are refused (memory: a 40 MP RGB image is 120 MB, and a
# reading keeps a few). A larger JPEG is decoded at 1/2, 1/4 or 1/8 of its
# size (PIL's draft, nearly free) as long as at least DECODED_PIXELS remain,
# which keeps the smallest re-read crops above the model's pixel budget.
MAX_IMAGE_PIXELS = 40_000_000
DECODED_PIXELS = 12_000_000
_TURNS = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}


def turn_ccw(image: Image.Image, degrees: int) -> Image.Image:
    return image.transpose(_TURNS[degrees]) if degrees else image


FIELDS = ("company", "nif_seller", "nif_buyer", "invoice_number", "date", "total", "iva_amount", "address")

# Fine-tuned Qwen3-VL-4B models, in models/<id>/: <id>-q6_k.gguf and
# <id>-mmproj-f16.gguf for llama-server, and processor/ (the adapter's config,
# tokenizer and image processor) for the prompt and the image size.
MODELS = [
    {"id": "v21", "name": "V21", "note": "em produção · o mais fiável nos campos"},
    {"id": "v23b2", "name": "V23b2", "note": "lê melhor os artigos · às vezes calcula IVA não impresso"},
    {"id": "v23b", "name": "V23b", "note": "melhor no holdout · artigos mais fracos"},
    {"id": "v23a", "name": "V23a", "note": "experiência · treinado do modelo base"},
    {"id": "v22", "name": "V22", "note": "experiência · séries de fatura corrigidas"},
]
for _model in MODELS:
    _folder = MODELS_DIR / _model["id"]
    _model["adapter_path"] = _folder / "processor"
    _model["gguf_path"] = _folder / f"{_model['id']}-q6_k.gguf"
    _model["mmproj_path"] = _folder / f"{_model['id']}-mmproj-f16.gguf"


def model_available(model: dict[str, Any]) -> bool:
    return all(
        path.is_file()
        for path in (model["adapter_path"] / "adapter_config.json", model["gguf_path"], model["mmproj_path"])
    )


def model_by_file(file_name: str | None) -> dict[str, Any] | None:
    return next((model for model in MODELS if model["gguf_path"].name == file_name), None)


# The model picked last (in the page, or at start), so the next start serves it again.
LAST_MODEL_FILE = Path(os.environ.get("TALAO_DATA", ROOT / "data")) / "last_model.txt"


def last_model_id() -> str:
    """The model used last, if it is still here; otherwise the first available (V21)."""
    try:
        chosen = LAST_MODEL_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        chosen = ""
    available = [model["id"] for model in MODELS if model_available(model)]
    return chosen if chosen in available else (available[0] if available else MODELS[0]["id"])


def remember_model(model_id: str) -> None:
    try:
        LAST_MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
        LAST_MODEL_FILE.write_text(model_id, encoding="utf-8")
    except OSError:
        pass  # only a convenience


class Engine:
    """Holds the processor for the served model and coordinates model switches."""

    def __init__(self, server_url: str):
        self.server_url = server_url
        self._lock = threading.Lock()
        self._active = 0
        self._switching: str | None = None
        self._runtime_key: str | None = None
        self._model: Any = None
        self._processor: Any = None
        self._orientation: Any = None  # the classifier, False when unavailable
        self._orientation_lock = threading.Lock()  # loaded once, even by concurrent readings
        self._server_process: subprocess.Popen | None = None  # the llama-server window this app started
        self._state: tuple[bool, dict[str, Any] | None] = (False, None)
        self._state_at = float("-inf")
        self._state_lock = threading.Lock()  # one look at a time; the others wait for its answer

    # -- status ---------------------------------------------------------------
    def _server_state(self) -> tuple[bool, dict[str, Any] | None]:
        """Is llama-server up, and the model it serves (None when unknown); asked
        at most every STATUS_SECONDS."""
        with self._state_lock:
            if time.monotonic() - self._state_at >= STATUS_SECONDS:
                running = llama_server_available(self.server_url)
                served = model_by_file(llama_server_model_file(self.server_url)) if running else None
                self._state, self._state_at = (running, served), time.monotonic()
            return self._state

    def status(self) -> dict[str, Any]:
        running, served = self._server_state()
        return {
            "server_running": running,
            "served": served["id"] if served else None,
            "switching": self._switching,
            "busy": self._active > 0,
            "models": [
                {"id": m["id"], "name": m["name"], "note": m["note"], "available": model_available(m)}
                for m in MODELS
            ],
        }

    # -- extraction -------------------------------------------------------------
    def _runtime(self, model: dict[str, Any]) -> tuple[Any, Any]:
        """The served model and its processor (the chat template and the resize rule).

        One processor serves every slot at once: each call passes its pixel
        budget explicitly, so nothing in it changes between calls.
        """
        from predict_qwen3_vl import load_runtime

        with self._lock:
            if self._runtime_key != model["id"]:
                self._model, self._processor = load_runtime(
                    adapter=model["adapter_path"], min_pixels=50176, max_pixels=MAX_PIXELS,
                    server_url=self.server_url, timeout=READ_TIMEOUT,
                )
                self._runtime_key = model["id"]
            return self._model, self._processor

    def _classifier(self) -> Any:
        """PaddleOCR's orientation classifier, or None when it is not installed."""
        if self._orientation is None:
            with self._orientation_lock:
                if self._orientation is None:  # another reading may have loaded it meanwhile
                    try:
                        from invoice_doc_orientation import DocOrientationClassifier

                        self._orientation = DocOrientationClassifier()
                    except (ImportError, FileNotFoundError) as error:
                        print(f"orientation classifier unavailable, using the model: {error}", file=sys.stderr)
                        self._orientation = False
        return self._orientation or None

    def _orient(self, llama_model: Any, processor: Any, taken: Image.Image) -> dict[str, Any]:
        """Turn the photo upright (after EXIF): the classifier, then the model if needed.

        Returns the turn, the upright photo focused on the receipt (cropped
        once, here, for the fields, the items and every re-read), its focus
        audit, the orientation audit and, when the model chose the turn, the
        winner's main answer, which read_fields reuses.

        scripts/evaluate_orientation_classifier.py: on the manual photos the
        classifier found every landscape turn, and never turned an upright
        photo. Below CLASSIFIER_CONFIDENCE (about 7% of turned photos, where
        its only two synthetic errors were) a landscape photo falls back to the
        model: the main reading of both turns, at once on two server slots,
        with the fields' own prompt and options, keeping the more plausible one.
        """
        from invoice_orientation import plausibility_score
        from invoice_preprocessing import prepare_invoice_image
        from predict_qwen3_vl import predict_invoice_image

        def upright(rotation: int, info: dict[str, Any], primary_raw: str | None = None,
                    prepared: tuple[Image.Image, dict[str, Any]] | None = None) -> dict[str, Any]:
            focused, focus = prepared or prepare_invoice_image(turn_ccw(taken, rotation), "receipt")
            return {"rotation": rotation, "image": focused, "focus": focus, "info": info, "primary_raw": primary_raw}

        landscape = taken.width > taken.height
        classifier = self._classifier()
        answer = classifier.upright_turn(taken) if classifier else None
        if answer and (not landscape or answer["confidence"] >= CLASSIFIER_CONFIDENCE):
            rotation = answer["rotation_ccw"]
            return upright(rotation, {"rotation_ccw": rotation, "method": "classifier" if rotation or landscape else "none",
                                      "confidence": round(answer["confidence"], 3)})
        if not landscape:
            return upright(0, {"rotation_ccw": 0, "method": "none"})

        def probe(rotation: int) -> tuple[int, int, tuple[Image.Image, dict[str, Any]], str]:
            focused, focus = prepare_invoice_image(turn_ccw(taken, rotation), "receipt")
            # Only the main reading: the re-reads run for the winner alone.
            result = predict_invoice_image(
                llama_model, processor, focused, **{**FIELD_OPTIONS, "nif_fallback": False, "company_fallback": False},
                preprocessing=focus,
            )
            return rotation, plausibility_score(result.get("prediction") or {}), (focused, focus), result["raw_output"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            probes = list(pool.map(probe, (90, 270)))
        rotation, _, prepared, primary_raw = max(probes, key=lambda item: item[1])  # ties keep 90, as before
        return upright(rotation, {
            "rotation_ccw": rotation, "method": "model",
            "classifier_confidence": round(answer["confidence"], 3) if answer else None,
            "plausibility": {str(r): score for r, score, _, _ in probes}}, primary_raw, prepared)

    @staticmethod
    def _open_image(data: bytes) -> Image.Image:
        """The photo, upright by its EXIF, in RGB, with as few full-size copies as possible."""
        too_large = ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                             f"A imagem é grande demais (mais de {MAX_IMAGE_PIXELS // 1_000_000} megapíxeis); "
                             "reduz-a e tenta de novo.", "too_large")
        try:
            handle = Image.open(io.BytesIO(data), formats=IMAGE_FORMATS)  # reads the header only
            width, height = handle.size
            if handle.format == "JPEG" and width * height > DECODED_PIXELS:
                scale = (DECODED_PIXELS / (width * height)) ** 0.5
                handle.draft(handle.mode, (math.ceil(width * scale), math.ceil(height * scale)))
            if handle.size[0] * handle.size[1] > MAX_IMAGE_PIXELS:
                raise too_large
            handle.load()
        except Image.DecompressionBombError as error:
            raise too_large from error
        except (UnidentifiedImageError, OSError, ValueError) as error:
            raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Não consegui abrir esta imagem (usa JPG, PNG ou WebP).",
                           "unsupported_image") from error
        image = ImageOps.exif_transpose(handle, in_place=False) if handle.getexif().get(0x0112, 1) != 1 else handle
        return image if image.mode == "RGB" else image.convert("RGB")

    def extract(self, data: bytes, with_items: bool, cancel: threading.Event | None = None) -> dict[str, Any]:
        """Read an invoice. Setting ``cancel`` (the client left) skips the calls to
        llama-server still to come, and the reading raises ReadingCancelled."""
        from invoice_dates import normalize_date
        from invoice_nif_fallback import normalize_nif
        from invoice_items import items_token_budget, items_total_check, receipt_category
        from predict_qwen3_vl import categorize_items, extract_items, predict_invoice_image

        with self._lock:
            if self._switching:
                raise ApiError(HTTPStatus.CONFLICT, f"A trocar para {self._switching}; tenta daqui a pouco.", "switching_model")
            self._active += 1
        cancel = cancel or threading.Event()
        try:
            image = self._open_image(data)  # first: a bad file is the caller's error, whatever the server's state
            running, model = self._server_state()
            if not running:
                raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "O servidor do modelo não está a correr.", "model_server_down")
            if model is None or not model_available(model):
                raise ApiError(HTTPStatus.CONFLICT, "O servidor tem um modelo que esta app não conhece.", "unknown_model")
            served, processor = self._runtime(model)
            llama_model = _Cancellable(served, cancel)
            started = time.perf_counter()
            oriented = self._orient(llama_model, processor, image)
            del image  # the focused copy is all the reading needs
            orientation_seconds = time.perf_counter() - started
            focused = oriented["image"]

            def read_fields() -> dict[str, Any]:
                # The company is re-read only when it came back empty or looks
                # like an address (COMPANY_REREAD), which keeps most readings
                # to one model pass.
                return predict_invoice_image(llama_model, processor, focused, **FIELD_OPTIONS,
                                             preprocessing=oriented["focus"], primary_raw=oriented["primary_raw"])

            def read_items() -> dict[str, Any]:
                # The purchased lines do not depend on the fields, so they are read
                # at the same time, on another of the server's slots, from the same
                # focused image (its encoding is shared with the fields' reading).
                return extract_items(llama_model, processor, focused, categorize=False, max_pixels=MAX_PIXELS,
                                     max_new_tokens=items_token_budget(focused.size))

            items = None
            pool = ThreadPoolExecutor(max_workers=2)
            try:
                pending_items = pool.submit(read_items) if with_items else None
                result = pool.submit(read_fields).result()
                fields_seconds = time.perf_counter() - started
                if pending_items:
                    items = pending_items.result()
            except BaseException:
                # The reading has failed: do not wait for the other half, and skip its next calls.
                cancel.set()
                pool.shutdown(wait=False, cancel_futures=True)
                raise
            pool.shutdown()
            if items is not None:
                # Categories need the company, so they come last (a short text-only pass).
                total = result["prediction"].get("total", "")
                categorize_items(llama_model, processor, items["items"],
                                 company=result["prediction"].get("company", ""))
                items["total_check"] = items_total_check(items["items"], total)
                items["receipt_category"] = receipt_category(items["items"])
            prediction = {field: str(result["prediction"].get(field) or "") for field in FIELDS}
            # YYYY-MM-DD, as the page's date fields and /v1 expect; other text stays as read.
            prediction["date"] = normalize_date(prediction["date"])
            return {
                "model": {"id": model["id"], "name": model["name"]},
                "fields": prediction,
                "nif_valid": {
                    role: (bool(normalize_nif(prediction[role])) if prediction[role] else None)
                    for role in ("nif_seller", "nif_buyer")
                },
                "items": None if items is None else [
                    {key: str(item.get(key) or "") for key in ("description", "quantity", "amount", "category", "section")}
                    for item in items["items"]
                ],
                "items_check": None if items is None else items["total_check"],
                "receipt_category": None if items is None else items["receipt_category"].get("category", ""),
                "rotation": oriented["rotation"],
                "orientation": oriented["info"],
                # An answer that hit its token budget: fields or lines after the cut are missing.
                "truncated": {"fields": bool(result.get("truncated")),
                              "items": None if items is None else bool(items.get("truncated"))},
                "seconds": {"orientation": round(orientation_seconds, 1), "fields": round(fields_seconds, 1),
                            "total": round(time.perf_counter() - started, 1)},
            }
        finally:
            with self._lock:
                self._active -= 1

    # -- model switch ------------------------------------------------------------
    def switch(self, model_id: str) -> dict[str, Any]:
        self._switch(model_id)
        return self.status()

    def ensure_model(self, model_id: str | None = None) -> str | None:
        """At start: serve model_id (or the one used last) unless llama-server already
        serves a model this app knows. Returns the model started, or None."""
        if llama_server_available(self.server_url) and model_by_file(llama_server_model_file(self.server_url)):
            return None
        chosen = model_id or last_model_id()
        self._switch(chosen)
        return chosen

    def _switch(self, model_id: str) -> None:
        model = next((m for m in MODELS if m["id"] == model_id), None)
        if model is None or not model_available(model):
            raise ApiError(HTTPStatus.NOT_FOUND, "Esse modelo não está disponível neste computador.")
        with self._lock:
            if self._switching:
                raise ApiError(HTTPStatus.CONFLICT, f"Já estou a trocar para {self._switching}.")
            if self._active:
                raise ApiError(HTTPStatus.CONFLICT, "Espera que a leitura em curso acabe.")
            self._switching = model["name"]
            self._runtime_key = self._model = self._processor = None
        try:
            if model_by_file(llama_server_model_file(self.server_url)) is model:
                remember_model(model["id"])
                return
            # A reading may be running that this app did not send (the site,
            # through the tunnel, talks to the same llama-server): never cut it.
            # A server that is up but does not say (too busy to answer) counts as busy.
            busy = llama_server_busy(self.server_url)
            if busy or (busy is None and llama_server_available(self.server_url)):
                raise ApiError(HTTPStatus.CONFLICT, "Espera que a leitura em curso acabe.")
            # Close the llama-server this app talks to (it holds the GPU), then
            # start the chosen one in its own window, as scripts/start_llama_server.ps1
            # is used by hand. Other llama-servers on this computer are left alone.
            self._stop_server()
            deadline = time.time() + 15
            while llama_server_available(self.server_url) and time.time() < deadline:
                time.sleep(0.5)
            if llama_server_available(self.server_url):  # not ours to stop: the new one could not bind
                raise ApiError(HTTPStatus.CONFLICT, "Não consegui fechar o servidor do modelo; "
                                                    "fecha a janela do llama-server e tenta de novo.")
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(ROOT / "scripts" / "start_llama_server.ps1"),
                       "-Model", str(model["gguf_path"]), "-Mmproj", str(model["mmproj_path"]),
                       "-LlamaCpp", str(MODELS_DIR / "llama_cpp"), "-Port", str(self._server_port())]
            # Its own window and process group, so llama-server keeps running when
            # this app stops; leave the parent's job object when that is allowed.
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                self._server_process = subprocess.Popen(
                    command, cwd=ROOT, creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0))
            except OSError:
                self._server_process = subprocess.Popen(command, cwd=ROOT, creationflags=flags)
            deadline = time.time() + 240
            while time.time() < deadline:
                if (llama_server_available(self.server_url)
                        and llama_server_model_file(self.server_url) == model["gguf_path"].name):
                    remember_model(model["id"])
                    return
                time.sleep(1)
            raise ApiError(HTTPStatus.GATEWAY_TIMEOUT, "O servidor do modelo não arrancou; vê a janela do llama-server.")
        finally:
            with self._lock:
                self._switching = None
            self._state_at = float("-inf")  # look again at the next status

    def _server_port(self) -> int:
        """The port of --llama-server-url (start_llama_server.ps1 -Port)."""
        parsed = urlparse(self.server_url)
        return parsed.port or (443 if parsed.scheme == "https" else 80)

    def _stop_server(self) -> None:
        """Stop the llama-server at server_url, and no other.

        The one this app started (its start_llama_server.ps1 window, with the
        llama-server under it) by its PID; then whatever llama-server.exe still
        listens on the URL's port, which covers one started by hand or by an
        earlier run of the app.
        """
        process, self._server_process = self._server_process, None
        if process is not None and process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        pid = listening_pid(self._server_port())
        if pid is not None and process_name(pid).lower() == "llama-server.exe":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)


class _Cancellable:
    """The served model for one reading: every call to llama-server first checks
    the reading's cancel event, so a reading given up stops at its next call."""

    def __init__(self, model: Any, cancel: threading.Event):
        self._model = model
        self._cancel = cancel

    def __getattr__(self, name: str) -> Any:  # slots, last_timings, ...
        return getattr(self._model, name)

    def generate(self, *args: Any, **kwargs: Any) -> Any:
        if self._cancel.is_set():
            raise ReadingCancelled()
        return self._model.generate(*args, cancel=self._cancel, **kwargs)

    def generate_text_only(self, *args: Any, **kwargs: Any) -> Any:
        if self._cancel.is_set():
            raise ReadingCancelled()
        return self._model.generate_text_only(*args, cancel=self._cancel, **kwargs)


def listening_pid(port: int) -> int | None:
    """The PID listening on a local TCP port (Windows netstat), or None."""
    try:
        output = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                check=False, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in output.splitlines():
        parts = line.split()
        # Proto, Local Address, Foreign Address, State, PID. The state is translated
        # on a Portuguese Windows ("ESCUTANDO"); a listening socket has no peer.
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[2] in ("0.0.0.0:0", "[::]:0") \
                and parts[1].rsplit(":", 1)[-1] == str(port) and parts[-1].isdigit():
            return int(parts[-1])
    return None


def process_name(pid: int) -> str:
    """The image name of a process (Windows tasklist), or "" when unknown."""
    try:
        output = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                text=True, check=False, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    first = output.strip().splitlines()[0] if output.strip() else ""
    return first.split('","')[0].strip('"') if first.startswith('"') else ""


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str, code: str = "internal"):
        super().__init__(message)
        self.status = status
        self.message = message  # Portuguese, for the page
        self.code = code        # stable, for /v1 (api_v1.ERRORS)
