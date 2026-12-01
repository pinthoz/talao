"""talão: a small local web app that reads an invoice photo with the served GGUF model.

It runs the benchmarked V21 configuration (prompt v3, receipt focus, single-pass
VAT, the tax ID and aggressive company re-reads) against the local
llama-server, plus the purchased items with a category each. Only the Python
standard library serves the page.

    .\\scripts\\start.ps1          # http://127.0.0.1:8790

Models live in models/ (see README.md), or wherever TALAO_MODELS points.

Results are not stored on disk; the page keeps a short archive in the browser.
"""
from __future__ import annotations

import argparse
import copy
import io
import ipaddress
import json
import mimetypes
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import os

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
MODELS_DIR = Path(os.environ.get("TALAO_MODELS", ROOT / "models")).resolve()
# The processor files are local; never reach for the Hugging Face Hub.
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: E402

from llama_server_client import (  # noqa: E402
    DEFAULT_SERVER_URL,
    llama_server_available,
    llama_server_model_file,
)

BASE_MODEL = "Qwen/Qwen3-VL-4B-Instruct"
MAX_PIXELS = 1003520
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# Below this, a landscape photo's turn is chosen by the invoice model instead.
CLASSIFIER_CONFIDENCE = 0.9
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


class Engine:
    """Holds the processor for the served model and coordinates model switches."""

    def __init__(self, server_url: str):
        self.server_url = server_url
        self._lock = threading.Lock()
        self._active = 0
        self._switching: str | None = None
        self._runtime_key: str | None = None
        self._model: Any = None
        self._processors: queue.SimpleQueue | None = None
        self._orientation: Any = None  # the classifier, False when unavailable

    # -- status ---------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        running = llama_server_available(self.server_url)
        served = model_by_file(llama_server_model_file(self.server_url)) if running else None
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
    def _runtime(self, model: dict[str, Any]) -> tuple[Any, queue.SimpleQueue]:
        from predict_qwen3_vl import load_runtime

        with self._lock:
            if self._runtime_key != model["id"]:
                llama_model, processor = load_runtime(
                    adapter=model["adapter_path"], base_model=BASE_MODEL,
                    cache_dir=MODELS_DIR / "hf_cache", min_pixels=50176,
                    max_pixels=MAX_PIXELS, precision="4bit", backend="llama-server",
                    server_url=self.server_url,
                )
                # One processor per server slot: predictions change its resolution.
                processors: queue.SimpleQueue = queue.SimpleQueue()
                processors.put(processor)
                for _ in range(max(1, getattr(llama_model, "slots", 1)) - 1):
                    processors.put(copy.deepcopy(processor))
                self._model, self._processors, self._runtime_key = llama_model, processors, model["id"]
            return self._model, self._processors

    def _classifier(self) -> Any:
        """PaddleOCR's orientation classifier, or None when it is not installed."""
        if self._orientation is None:
            try:
                from invoice_doc_orientation import DocOrientationClassifier

                self._orientation = DocOrientationClassifier()
            except (ImportError, FileNotFoundError) as error:
                print(f"orientation classifier unavailable, using the model: {error}", file=sys.stderr)
                self._orientation = False
        return self._orientation or None

    def _orient(self, llama_model: Any, processors: queue.SimpleQueue,
                image: Image.Image) -> tuple[int, Image.Image, dict[str, Any]]:
        """Turn the photo upright: EXIF, then the classifier, then the model if needed.

        scripts/evaluate_orientation_classifier.py: on the manual photos the
        classifier found every landscape turn, and never turned an upright
        photo. Below CLASSIFIER_CONFIDENCE (about 7% of turned photos, where
        its only two synthetic errors were) a landscape photo falls back to the
        model: the main reading of both turns, at once on the two server slots,
        keeping the more plausible one, as predict_with_orientation does.
        """
        from invoice_orientation import plausibility_score
        from predict_qwen3_vl import predict_invoice_image

        taken = ImageOps.exif_transpose(image).convert("RGB")
        landscape = taken.width > taken.height
        classifier = self._classifier()
        answer = classifier.upright_turn(taken) if classifier else None
        if answer and (not landscape or answer["confidence"] >= CLASSIFIER_CONFIDENCE):
            rotation = answer["rotation_ccw"]
            return rotation, turn_ccw(taken, rotation), {
                "rotation_ccw": rotation, "method": "classifier" if rotation or landscape else "none",
                "confidence": round(answer["confidence"], 3)}
        if not landscape:
            return 0, taken, {"rotation_ccw": 0, "method": "none"}

        def probe(rotation: int) -> tuple[int, int]:
            processor = processors.get()
            try:
                result = predict_invoice_image(
                    llama_model, processor, turn_ccw(taken, rotation), max_new_tokens=256,
                    total_fallback=False, iva_fallback=False, iva_single_pass=False, nif_fallback=False,
                    seller_header_fallback=False, invoice_fallback=False, company_fallback=False,
                    postprocess=False, prompt_version="v3", image_focus="receipt", hybrid_profile="manual",
                    primary_max_pixels=MAX_PIXELS, fallback_max_pixels=MAX_PIXELS,
                )
            finally:
                processors.put(processor)
            return rotation, plausibility_score(result.get("prediction") or {})

        with ThreadPoolExecutor(max_workers=2) as pool:
            scores = list(pool.map(probe, (90, 270)))
        rotation = max(scores, key=lambda item: item[1])[0]  # ties keep 90, as before
        return rotation, turn_ccw(taken, rotation), {
            "rotation_ccw": rotation, "method": "model",
            "classifier_confidence": round(answer["confidence"], 3) if answer else None,
            "plausibility": {str(r): score for r, score in scores}}

    def extract(self, data: bytes, with_items: bool) -> dict[str, Any]:
        from invoice_nif_fallback import normalize_nif
        from invoice_preprocessing import prepare_invoice_image
        from predict_qwen3_vl import extract_items, predict_invoice_image

        with self._lock:
            if self._switching:
                raise ApiError(HTTPStatus.CONFLICT, f"A trocar para {self._switching}; tenta daqui a pouco.")
            self._active += 1
        try:
            if not llama_server_available(self.server_url):
                raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "O servidor do modelo não está a correr.")
            model = model_by_file(llama_server_model_file(self.server_url))
            if model is None or not model_available(model):
                raise ApiError(HTTPStatus.CONFLICT, "O servidor tem um modelo que esta app não conhece.")
            try:
                with Image.open(io.BytesIO(data)) as handle:
                    handle.load()
                    image = handle.copy()
            except (UnidentifiedImageError, OSError) as error:
                raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Não consegui abrir esta imagem (usa JPG, PNG ou WebP).") from error
            llama_model, processors = self._runtime(model)
            started = time.perf_counter()
            rotation, upright, orientation = self._orient(llama_model, processors, image)
            orientation_seconds = time.perf_counter() - started
            processor = processors.get()
            try:
                # The benchmarked configuration (scripts/evaluate_qwen_v21.ps1), once,
                # on the chosen orientation.
                result = predict_invoice_image(
                    llama_model, processor, upright,
                    max_new_tokens=256, total_fallback=False, iva_fallback=False, iva_single_pass=True,
                    nif_fallback=True, nif_single_valid=True, seller_header_fallback=False,
                    invoice_fallback=False, company_fallback=True, company_fallback_policy="aggressive",
                    fallback_batch_size=2, postprocess=False, prompt_version="v3", image_focus="receipt",
                    hybrid_profile="manual", iva_fallback_policy="invalid",
                    primary_max_pixels=MAX_PIXELS, fallback_max_pixels=MAX_PIXELS,
                )
                fields_seconds = time.perf_counter() - started
                items = None
                if with_items:
                    items = extract_items(
                        llama_model, processor, prepare_invoice_image(upright, "receipt")[0],
                        total=result["prediction"].get("total", ""),
                        company=result["prediction"].get("company", ""),
                        max_pixels=MAX_PIXELS,
                    )
            finally:
                processors.put(processor)
            prediction = {field: str(result["prediction"].get(field) or "") for field in FIELDS}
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
                "rotation": rotation,
                "orientation": orientation,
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
            self._runtime_key = self._model = self._processors = None
        try:
            if model_by_file(llama_server_model_file(self.server_url)) is model:
                return
            # Close any llama-server (it holds the GPU), then start the chosen one
            # in its own window, as scripts/start_llama_server.ps1 is used by hand.
            subprocess.run(["taskkill", "/IM", "llama-server.exe", "/F"], capture_output=True, check=False)
            deadline = time.time() + 15
            while llama_server_available(self.server_url) and time.time() < deadline:
                time.sleep(0.5)
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(ROOT / "scripts" / "start_llama_server.ps1"),
                       "-Model", str(model["gguf_path"]), "-Mmproj", str(model["mmproj_path"]),
                       "-LlamaCpp", str(MODELS_DIR / "llama_cpp")]
            # Its own window and process group, so llama-server keeps running when
            # this app stops; leave the parent's job object when that is allowed.
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            try:
                subprocess.Popen(command, cwd=ROOT,
                                 creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0))
            except OSError:
                subprocess.Popen(command, cwd=ROOT, creationflags=flags)
            deadline = time.time() + 240
            while time.time() < deadline:
                if (llama_server_available(self.server_url)
                        and llama_server_model_file(self.server_url) == model["gguf_path"].name):
                    return
                time.sleep(1)
            raise ApiError(HTTPStatus.GATEWAY_TIMEOUT, "O servidor do modelo não arrancou; vê a janela do llama-server.")
        finally:
            with self._lock:
                self._switching = None


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def make_handler(engine: Engine):
    class Handler(BaseHTTPRequestHandler):
        server_version = "talao/1"

        def log_message(self, format: str, *args: Any) -> None:  # quieter console
            if not self.path.startswith("/api/status"):
                sys.stderr.write(f"{time.strftime('%H:%M:%S')} {format % args}\n")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _local_client(self) -> bool:
            try:
                return ipaddress.ip_address(self.client_address[0]).is_loopback
            except ValueError:
                return False

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/api/status":
                return self._json(HTTPStatus.OK, {**engine.status(), "can_switch": self._local_client()})
            relative = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (STATIC / relative).resolve()
            if STATIC not in target.parents or not target.is_file():
                return self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type.endswith("javascript"):
                content_type += "; charset=utf-8"
            self._send(HTTPStatus.OK, target.read_bytes(), content_type)

        def do_POST(self) -> None:  # noqa: N802
            path, _, query = self.path.partition("?")
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_UPLOAD_BYTES:
                    raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "A imagem tem mais de 25 MB.")
                body = self.rfile.read(length) if length else b""
                if path == "/api/extract":
                    if not body:
                        raise ApiError(HTTPStatus.BAD_REQUEST, "Não recebi nenhuma imagem.")
                    return self._json(HTTPStatus.OK, engine.extract(body, with_items="items=0" not in query))
                if path == "/api/model":
                    if not self._local_client():
                        raise ApiError(HTTPStatus.FORBIDDEN, "Só este computador pode trocar de modelo.")
                    model_id = json.loads(body or b"{}").get("id", "")
                    return self._json(HTTPStatus.OK, engine.switch(str(model_id)))
                raise ApiError(HTTPStatus.NOT_FOUND, "Pedido desconhecido.")
            except ApiError as error:
                self._json(error.status, {"error": error.message})
            except (ValueError, json.JSONDecodeError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "Pedido inválido."})
            except Exception as error:  # report, keep serving
                sys.stderr.write(f"error: {error!r}\n")
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Erro ao ler a fatura: {error}"})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1",
                        help="0.0.0.0 opens it to the local network (e.g. a phone); only this computer can switch models.")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--llama-server-url", default=DEFAULT_SERVER_URL)
    args = parser.parse_args()
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("image/svg+xml", ".svg")
    engine = Engine(args.llama_server_url)
    class Server(ThreadingHTTPServer):
        # On Windows SO_REUSEADDR lets a second server bind a port that is in
        # use, and the first one keeps getting the requests; fail instead.
        allow_reuse_address = sys.platform != "win32"
        daemon_threads = True

    try:
        server = Server((args.host, args.port), make_handler(engine))
    except OSError as error:
        raise SystemExit(f"Port {args.port} is already in use ({error}). Close the other app, "
                         f"or start this one with -Port <another port>.")
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print(f"talão at http://{shown}:{args.port}  (llama-server: {args.llama_server_url})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
