"""talão: the web app and its API, served by FastAPI (uvicorn).

    .\\scripts\\start.ps1          # http://127.0.0.1:8790 (the page), /v1 (the API), /docs

Routes:
    /                 the page: the React app built into web/dist (any other path too,
                      so the app's own routes work on reload)
    /api/...          the page's own calls (not part of the API; may change):
                      reading, the model, the history (store.py) and spending
    /v1/...           the public API (app/api_v1.py; docs/API.md)
    /docs             the API documentation (app/docs/index.html); /docs/swagger is FastAPI's
                      Swagger UI, /v1/openapi.json the schema

The reading itself is in engine.py; nothing here touches the model. The history
(store.py) keeps every reading and its photo in data/talao.db.

Access: the full app answers only to its own names in the Host header (localhost,
127.0.0.1, [::1], this computer's addresses and, when it listens on the network,
its name), so a web page cannot reach it through DNS rebinding. Switching models
and deleting the whole history need this computer (a loopback client and Host).
CORS (TALAO_CORS_ORIGINS) applies to /v1 only. The --api-only server (behind the
tunnel) is protected by its API key instead.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import io
import ipaddress
import json
import logging
import os
import socket
import sys
import threading
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.requests import ClientDisconnect  # noqa: E402

import api_v1  # noqa: E402
from engine import DEFAULT_SERVER_URL, IMAGE_FORMATS, MAX_UPLOAD_BYTES, ApiError, Engine  # noqa: E402  (engine puts src/ on the path)
from llama_server_client import LlamaServerError, ReadingCancelled  # noqa: E402
from store import Store, StoreError  # noqa: E402

log = logging.getLogger("talao")

WEB_DIST = APP_DIR.parent / "web" / "dist"  # `npm run build` in web/
DOCS_PAGE = APP_DIR / "docs" / "index.html"  # the API documentation, one file
BUILD_MISSING = """<!doctype html><meta charset="utf-8"><title>talão</title>
<body style="font:16px system-ui;margin:3rem;max-width:40rem">
<h1>The page has not been built yet</h1>
<p>In <code>web/</code> run <code>npm install</code> and <code>npm run build</code>
(<code>scripts/start.ps1</code> does this when Node is installed). The API works already:
<a href="/docs">/docs</a>.</p></body>"""
# Multipart and base64 add a little to the image's own size.
MAX_V1_BODY = MAX_UPLOAD_BYTES + 1024 * 1024 + MAX_UPLOAD_BYTES // 3
MAX_SAVE_BODY = 20 * 1024 * 1024
# Larger images are refused before the engine decodes them (a small PNG can
# claim billions of pixels).
MAX_IMAGE_PIXELS = 40_000_000
# Readings in flight or waiting for llama-server (/api/extract and /v1/extract
# together); more answer 503 "busy". llama-server has 4 slots, a reading uses 2.
# Behind the tunnel (--api-only) fewer wait: the site gives up after 55 s.
MAX_READINGS = int(os.environ.get("TALAO_MAX_READINGS", "12"))
MAX_READINGS_API_ONLY = int(os.environ.get("TALAO_MAX_READINGS", "6"))
# A client that left before its answer (nginx's code; nobody reads it).
CLIENT_GONE = 499
# Stored photos and thumbnails are bytes a client sent: never let a browser run them as a page.
IMAGE_HEADERS = {"Cache-Control": "private, max-age=86400", "Content-Security-Policy": "default-src 'none'",
                 "X-Content-Type-Options": "nosniff"}
# What a failed call to llama-server raises (engine.py and src/ use urllib).
MODEL_SERVER_ERRORS = (LlamaServerError, ConnectionError, urllib.error.URLError, TimeoutError)
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}
BUSY_PT = "O modelo está ocupado; tenta daqui a pouco."
MODEL_DOWN_PT = "O servidor do modelo não respondeu; vê se o llama-server está a correr."


class TooManyPixels(Exception):
    def __init__(self, pixels: int | None):
        super().__init__(pixels)
        self.pixels = pixels


# -- hosts -------------------------------------------------------------------------------
def _host_name(header: str) -> str:
    """'localhost:5173' -> 'localhost', '[::1]:8790' -> '::1'."""
    host = header.strip().lower()
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def _is_loopback(name: str) -> bool:
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def machine_addresses() -> set[str]:
    """This computer's own IP addresses (an IP literal in Host cannot come from DNS rebinding)."""
    addresses: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            addresses.add(str(info[4][0]).split("%", 1)[0].lower())
    except OSError:
        pass
    try:  # the address of the default route (no packet is sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            addresses.add(probe.getsockname()[0])
    except OSError:
        pass
    return addresses


def allowed_hosts(bind_host: str = "127.0.0.1", extra: Iterable[str] = ()) -> set[str]:
    """The names the full app answers to in the Host header (any port)."""
    names = set(LOOPBACK_NAMES) | machine_addresses()
    bind = _host_name(bind_host)
    if not _is_loopback(bind):  # on the network: also this computer's name
        hostname = socket.gethostname().lower()
        names |= {hostname, f"{hostname}.local", socket.getfqdn().lower()}
        if bind not in ("0.0.0.0", "::", ""):
            names.add(bind)
    names |= {_host_name(name) for name in extra if name.strip()}
    names |= {_host_name(name) for name in os.environ.get("TALAO_ALLOWED_HOSTS", "").split(",") if name.strip()}
    return names


# -- request checks (FastAPI dependencies) --------------------------------------------
def _client_is_loopback(request: Request) -> bool:
    try:
        return ipaddress.ip_address(request.client.host if request.client else "").is_loopback
    except ValueError:
        return request.client is not None and request.client.host == "testclient"


def is_local(request: Request) -> bool:
    """A request from this computer: a loopback client that used a loopback name
    (the Vite dev server forwards a phone's calls from 127.0.0.1, with the phone's Host)."""
    return _client_is_loopback(request) and _is_loopback(_host_name(request.headers.get("host") or ""))


def local_only(request: Request) -> None:
    if not is_local(request):
        raise ApiError(403, "Só este computador pode fazer isto.", "forbidden")


def same_origin(request: Request) -> None:
    """The page's /api calls come from its own origin; another site's page must
    not drive this app (switch models, read invoices) from a browser."""

    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1].rstrip("/") != (request.headers.get("host") or ""):
        raise ApiError(403, "Pedido de outro site recusado.", "forbidden")


def require_api_key(request: Request) -> None:
    if not api_v1.authorized(request.headers):
        raise api_v1.RequestError("unauthorized")


async def read_body(request: Request, limit: int, error: Exception) -> bytes:
    """The body, refused as soon as it passes the limit (whatever Content-Length said)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise error
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise error
        chunks.append(chunk)
    return b"".join(chunks)


def image_pixels(data: bytes) -> int | None:
    """Width x height from the image's header (nothing decoded); None when it is
    not a JPEG, PNG or WebP PIL can read (the engine then answers unsupported_image)."""
    try:
        with Image.open(io.BytesIO(data), formats=IMAGE_FORMATS) as image:
            width, height = image.size
    except Image.DecompressionBombError as error:
        raise TooManyPixels(None) from error
    except Exception:  # noqa: BLE001 - not an image PIL knows: the engine's error
        return None
    return width * height


def decode_data_url(text: str) -> tuple[str, bytes] | None:
    """'data:image/jpeg;base64,...' -> ('image/jpeg', bytes); only JPEG, PNG and
    WebP (an SVG could carry a script, served from the app's own origin)."""
    head, sep, payload = text.partition(",")
    if not sep or not head.startswith("data:") or not head.endswith(";base64"):
        return None
    media = head[5:-7].lower()
    if media not in api_v1.IMAGE_TYPES:
        return None
    try:
        return media, base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        return None


class Readings:
    """At most `limit` readings at once; the next ones are told to come back.
    Counted on the event loop, so waiting never holds a worker thread."""

    def __init__(self, limit: int):
        self.limit = limit
        self.active = 0

    def take(self) -> bool:
        if self.active >= self.limit:
            return False
        self.active += 1
        return True

    def release(self) -> None:
        self.active -= 1


class _ApiCORS:
    """CORSMiddleware for /v1 only: the page's /api calls and the history stay same-origin."""

    def __init__(self, app: Any, **options: Any):
        self.app = app
        self.cors = CORSMiddleware(app, **options)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/v1/"):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)


# -- the app ----------------------------------------------------------------------------
API_ONLY_PATHS = ("/v1/", "/docs")


def create_app(engine: Any, web_dir: Path = WEB_DIST, store: Store | None = None, api_only: bool = False,
               bind_host: str = "127.0.0.1", hosts: Iterable[str] = ()) -> FastAPI:
    """The FastAPI app around an engine (Engine, or a stand-in in the tests) and the history.

    api_only serves the public API (/v1, /docs) and nothing else: no page, no history,
    no model switching. That is what a tunnel exposes to the site (site/,
    scripts/tunnel.ps1); it needs TALAO_API_KEY. bind_host (and hosts) say which
    Host headers the full app answers (allowed_hosts)."""
    history = None if api_only else (store or Store())
    readings = Readings(MAX_READINGS_API_ONLY if api_only else MAX_READINGS)

    app = FastAPI(
        title="talão API",
        version=api_v1.API_VERSION,
        description="Reads Portuguese invoices and receipts from a photo, on this computer. Send an image; "
                    "get the seller, tax IDs, date, number, total, VAT and the purchased items with a "
                    "category each. See docs/API.md.",
        docs_url="/docs/swagger",
        redoc_url=None,
        openapi_url="/v1/openapi.json",
    )
    app.state.engine = engine  # main() starts the model through it
    app.state.allowed_hosts = None if api_only else allowed_hosts(bind_host, hosts)
    app.state.readings = readings
    origins = [origin.strip().rstrip("/") for origin in os.environ.get("TALAO_CORS_ORIGINS", "").split(",")
               if origin.strip()]
    if origins:
        app.add_middleware(_ApiCORS, allow_origins=origins, allow_methods=["GET", "POST", "OPTIONS"],
                           allow_headers=["Content-Type", "Authorization", "X-API-Key"], max_age=600)

    if api_only:
        @app.middleware("http")
        async def only_the_api(request: Request, call_next):
            if not request.url.path.startswith(API_ONLY_PATHS):
                return JSONResponse({"error": {"code": "not_found", "message": "Only the API (/v1) is served here."}},
                                    status_code=404)
            return await call_next(request)

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/api/", "/v1/")):
            # The photos and thumbnails set their own (they never change).
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    if not api_only:
        @app.middleware("http")  # added last, so it runs first
        async def known_host(request: Request, call_next):
            if _host_name(request.headers.get("host") or "") not in app.state.allowed_hosts:
                if request.url.path.startswith("/v1/"):
                    return v1_error(api_v1.RequestError("forbidden", "Unknown Host header; use this computer's "
                                                                     "address (127.0.0.1) or set TALAO_ALLOWED_HOSTS."))
                return JSONResponse({"error": "Endereço desconhecido: abre a app em http://127.0.0.1."},
                                    status_code=403)
            return await call_next(request)

    # Errors: /v1 answers {"error": {"code", "message"}}; the page gets its Portuguese text.
    def v1_error(error: api_v1.RequestError) -> JSONResponse:
        return JSONResponse(error.body(), status_code=int(error.status))

    def is_v1(request: Request) -> bool:
        return request.url.path.startswith("/v1/")

    @app.exception_handler(api_v1.RequestError)
    async def request_error(request: Request, error: api_v1.RequestError) -> JSONResponse:
        if is_v1(request):
            return v1_error(error)
        return JSONResponse({"error": "Pedido inválido."}, status_code=int(error.status))

    @app.exception_handler(ApiError)
    async def engine_error(request: Request, error: ApiError) -> JSONResponse:
        if is_v1(request):
            return v1_error(api_v1.RequestError(error.code if error.code in api_v1.ERRORS else "internal"))
        return JSONResponse({"error": error.message}, status_code=int(error.status))

    @app.exception_handler(StoreError)
    async def store_error(request: Request, error: StoreError) -> JSONResponse:
        return JSONResponse({"error": f"Fatura inválida: {error}"}, status_code=400)

    @app.exception_handler(TooManyPixels)
    async def too_many_pixels(request: Request, error: TooManyPixels) -> JSONResponse:
        megapixels = MAX_IMAGE_PIXELS // 1_000_000
        if is_v1(request):
            return v1_error(api_v1.RequestError("too_large", f"The image has more than {megapixels} megapixels."))
        return JSONResponse({"error": f"A imagem tem mais de {megapixels} megapíxeis."}, status_code=413)

    for model_server_error in MODEL_SERVER_ERRORS:
        @app.exception_handler(model_server_error)
        async def model_server_down(request: Request, error: Exception) -> JSONResponse:
            log.warning("llama-server failed on %s: %s", request.url.path, error)
            if is_v1(request):
                return v1_error(api_v1.RequestError("model_server_down", "The model server (llama-server) did "
                                                    "not answer or failed; check that it is running."))
            return JSONResponse({"error": MODEL_DOWN_PT}, status_code=503)

    @app.exception_handler(ClientDisconnect)
    @app.exception_handler(ReadingCancelled)
    async def client_gone(request: Request, error: Exception) -> Response:
        # The client left (mid-upload, or while its invoice was read): nobody reads this answer.
        return Response(status_code=CLIENT_GONE)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        if is_v1(request):
            return v1_error(api_v1.RequestError("bad_request"))
        return JSONResponse({"error": "Pedido inválido."}, status_code=400)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # A bug, not the caller's error: log it with its traceback. (Starlette re-raises
        # it after this answer, so the test client can see it too.)
        log.error("Unexpected error on %s %s", request.method, request.url.path, exc_info=error)
        if is_v1(request):
            return v1_error(api_v1.RequestError("internal"))
        return JSONResponse({"error": f"Erro inesperado: {error}"}, status_code=500)

    # -- reading (the page's and the API's) ------------------------------------------------
    def read_invoice(image: bytes, with_items: bool, cancel: threading.Event) -> dict[str, Any]:
        """In a worker thread: refuse decompression bombs, then read."""
        pixels = image_pixels(image)
        if pixels is not None and pixels > MAX_IMAGE_PIXELS:
            raise TooManyPixels(pixels)
        return engine.extract(image, with_items, cancel)

    async def read_while_connected(request: Request, image: bytes, with_items: bool) -> dict[str, Any]:
        """read_invoice, given up when the client leaves (the site stops waiting after
        55 s): the engine skips its remaining calls, and the reading frees its place."""
        cancel = threading.Event()

        async def watch() -> None:
            # The body is read, so the next message is http.disconnect, when the client
            # leaves. (request.is_disconnected() never sees it through the middlewares.)
            while (await request.receive())["type"] != "http.disconnect":
                pass
            cancel.set()

        watcher = asyncio.create_task(watch())
        try:
            return await run_in_threadpool(read_invoice, image, with_items, cancel)
        finally:
            watcher.cancel()

    def busy(request: Request) -> Exception:
        return api_v1.RequestError("busy") if is_v1(request) else ApiError(503, BUSY_PT, "busy")

    # -- the page's own routes ---------------------------------------------------------
    @app.get("/api/status", include_in_schema=False)
    def page_status(request: Request) -> dict[str, Any]:
        return {**engine.status(), "can_switch": is_local(request)}

    @app.post("/api/extract", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def page_extract(request: Request, items: str = "1") -> dict[str, Any]:
        try:
            with_items = api_v1._truthy(items, True)
        except api_v1.RequestError as error:
            raise ApiError(400, "Opção items inválida (usa 1 ou 0).", "bad_request") from error
        if not readings.take():
            raise busy(request)
        try:
            body = await read_body(request, MAX_UPLOAD_BYTES,
                                   ApiError(413, "A imagem tem mais de 25 MB.", "too_large"))
            if not body:
                raise ApiError(400, "Não recebi nenhuma imagem.", "no_image")
            return await read_while_connected(request, body, with_items)
        finally:
            readings.release()

    @app.post("/api/model", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def page_switch_model(request: Request) -> dict[str, Any]:
        if not is_local(request):
            raise ApiError(403, "Só este computador pode trocar de modelo.", "forbidden")
        if not (request.headers.get("content-type") or "").startswith("application/json"):
            raise ApiError(400, "Pedido inválido.", "bad_request")
        body = await read_body(request, 64 * 1024, ApiError(413, "Pedido demasiado grande.", "too_large"))
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise ApiError(400, "Pedido inválido.", "bad_request") from error
        model_id = str(payload.get("id", "")) if isinstance(payload, dict) else ""
        return await run_in_threadpool(engine.switch, model_id)

    # -- the history (the page's own; same-origin writes) --------------------------------
    def filters(q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> dict[str, str]:
        return {"q": q, "category": category, "date_from": date_from, "date_to": date_to}

    @app.get("/api/readings", include_in_schema=False)
    def list_readings(q: str = "", category: str = "", date_from: str = "", date_to: str = "",
                      sort: str = "date", order: str = "desc", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """A page of the history; rows have has_thumb (and thumb ""): /api/readings/{id}/thumb serves it."""
        return history.search(q, category, date_from, date_to, sort, order, limit, offset)

    @app.get("/api/readings/export.csv", include_in_schema=False)
    def export_csv(items: int = 0, q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> Response:
        rows = history.all(**filters(q, category, date_from, date_to), sort="date", order="asc")
        name = "talao-artigos.csv" if items else "talao-faturas.csv"
        return Response(Store.to_csv(rows, with_items=bool(items)), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/readings/export.json", include_in_schema=False)
    def export_json() -> Response:
        rows = history.all(sort="read_at", order="asc")  # no photos, no thumbnails
        body = json.dumps({"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "readings": rows},
                          ensure_ascii=False, indent=2)
        return Response(body, media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="talao-historico.json"'})

    @app.get("/api/readings/duplicates", include_in_schema=False)
    def count_duplicates() -> dict[str, Any]:
        """Readings the lists leave out because that invoice is already in the history."""
        return {"count": history.duplicates()}

    @app.delete("/api/readings/duplicates", include_in_schema=False,
                dependencies=[Depends(same_origin), Depends(local_only)])
    def delete_duplicates(confirm: int = 0) -> dict[str, Any]:
        if confirm != 1:
            raise ApiError(400, "Para apagar as repetidas, confirma (confirm=1).", "bad_request")
        return {"deleted": history.delete_duplicates()}

    @app.get("/api/readings/{reading_id}", include_in_schema=False)
    def get_reading(reading_id: str) -> dict[str, Any]:
        reading = history.get(reading_id)
        if not reading:
            raise ApiError(404, "Essa fatura não está no histórico.", "not_found")
        return reading

    @app.get("/api/readings/{reading_id}/photo", include_in_schema=False)
    def get_photo(reading_id: str) -> Response:
        photo = history.photo(reading_id)
        if photo is None:
            raise ApiError(404, "Essa fatura não tem foto guardada.", "not_found")
        return Response(photo, media_type="image/jpeg", headers=IMAGE_HEADERS)

    @app.get("/api/readings/{reading_id}/thumb", include_in_schema=False)
    def get_thumb(reading_id: str) -> Response:
        thumb = history.thumb(reading_id)
        decoded = decode_data_url(thumb) if thumb else None
        if decoded is None:
            raise ApiError(404, "Essa fatura não tem miniatura guardada.", "not_found")
        media, data = decoded
        return Response(data, media_type=media, headers=IMAGE_HEADERS)

    @app.post("/api/readings", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def save_reading(request: Request) -> dict[str, Any]:
        body = await read_body(request, MAX_SAVE_BODY,
                               ApiError(413, "A fatura é demasiado grande para guardar.", "too_large"))
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise ApiError(400, "Pedido inválido.", "bad_request") from error
        return await run_in_threadpool(history.save, payload)

    @app.delete("/api/readings/{reading_id}", include_in_schema=False, dependencies=[Depends(same_origin)])
    def delete_reading(reading_id: str) -> dict[str, Any]:
        if not history.delete(reading_id):
            raise ApiError(404, "Essa fatura não está no histórico.", "not_found")
        return {"deleted": 1}

    @app.delete("/api/readings", include_in_schema=False, dependencies=[Depends(same_origin), Depends(local_only)])
    def delete_all_readings(confirm: int = 0) -> dict[str, Any]:
        if confirm != 1:
            raise ApiError(400, "Para apagar tudo, confirma (confirm=1).", "bad_request")
        return {"deleted": history.delete_all()}

    @app.get("/api/stats", include_in_schema=False)
    def stats(date_from: str = "", date_to: str = "") -> dict[str, Any]:
        return history.stats(date_from, date_to)

    @app.get("/api/storage", include_in_schema=False)
    def storage() -> dict[str, Any]:
        files = [history.path, history.path.with_name(history.path.name + "-wal")]
        size = sum(path.stat().st_size for path in files if path.exists())
        return {"path": str(history.path), "bytes": size, "readings": history.count()}

    # -- the public API ------------------------------------------------------------------
    @app.get("/docs", include_in_schema=False)
    @app.get("/docs/", include_in_schema=False)
    def docs_page() -> FileResponse:
        """The API documentation, in the app's own design (Swagger UI: /docs/swagger)."""
        return FileResponse(DOCS_PAGE, media_type="text/html", headers={"Cache-Control": "no-cache"})

    @app.get("/v1/health", response_model=api_v1.Health, tags=["v1"],
             summary="Is the app up, and is a model being served?")
    def health() -> dict[str, Any]:
        status = engine.status()
        return {"status": "ok", "api_version": api_v1.API_VERSION,
                "model_server": "up" if status["server_running"] else "down",
                "served_model": status["served"], "switching": bool(status["switching"]),
                "api_key_required": bool(api_v1.api_key())}

    @app.get("/v1/models", response_model=api_v1.Models, tags=["v1"], dependencies=[Depends(require_api_key)],
             summary="The models on this computer, and the one being served",
             responses=api_v1.error_responses("unauthorized"))
    def models() -> dict[str, Any]:
        status = engine.status()
        return {"served": status["served"],
                "models": [{**model, "served": model["id"] == status["served"]} for model in status["models"]]}

    @app.post("/v1/extract", response_model=api_v1.Invoice, tags=["v1"], dependencies=[Depends(require_api_key)],
              summary="Read an invoice",
              description="Send the image as raw bytes, as a multipart field named `image`, or as JSON "
                          "`{\"image_base64\": ...}`. A reading takes 5-25 s; set client timeouts to minutes. "
                          f"At most {readings.limit} readings run or wait at once; more get 503 `busy`.",
              openapi_extra=api_v1.EXTRACT_OPENAPI,
              responses=api_v1.error_responses("no_image", "bad_request", "unauthorized", "too_large",
                                               "unsupported_image", "unknown_model", "model_server_down",
                                               "switching_model", "busy", "internal"))
    async def extract(request: Request) -> dict[str, Any]:
        if not readings.take():
            raise busy(request)
        try:
            body = await read_body(request, MAX_V1_BODY, api_v1.RequestError("too_large"))
            path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            # Multipart and base64 parsing of up to ~35 MB: in a worker thread, not on the event loop.
            image, options = await run_in_threadpool(api_v1.parse_extract_request, path, request.headers, body)
            del body
            if len(image) > MAX_UPLOAD_BYTES:
                raise api_v1.RequestError("too_large")
            result = await read_while_connected(request, image, options["items"])
        finally:
            readings.release()
        return api_v1.public_result(result)

    @app.api_route("/v1/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    def v1_not_found(rest: str) -> None:
        raise api_v1.RequestError("not_found")

    # -- the page itself (last, so the routes above win) ----------------------------------
    # Hashed bundles never change, so they are cached; everything else that is not
    # a file (/, /historico, ...) gets index.html and the React router takes over.
    web = web_dir.resolve()
    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        if path.startswith("api/"):
            raise ApiError(404, "Pedido desconhecido.", "not_found")
        target = (web / path).resolve()
        if path and web in target.parents and target.is_file():
            return FileResponse(target)
        index = web / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(BUILD_MISSING, status_code=503)
    return app



class _QuietPolling(logging.Filter):
    """Leave the page's status polling (every 6 s) out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return "/api/status" not in message and "/v1/health" not in message


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1",
                        help="0.0.0.0 opens it to the local network; only this computer can switch models.")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--llama-server-url", default=os.environ.get("TALAO_LLAMA_SERVER_URL", DEFAULT_SERVER_URL))
    parser.add_argument("--api-only", action="store_true",
                        help="Serve only the API (/v1), for a tunnel to the site; needs TALAO_API_KEY. "
                             "Never starts or switches a model (the main app does).")
    parser.add_argument("--model", default=None,
                        help="Model to serve at start when none is: 'auto' (the one used last, V21 the first "
                             "time), a model id (v21, v23b2, ...), or 'none'. Default: auto; none with --api-only.")
    args = parser.parse_args()
    # The app is made here, not on import: the API-only server must never open the
    # history (data/talao.db), which the main app may be writing to.
    if args.api_only:
        if not api_v1.api_key():
            raise SystemExit("--api-only needs a key: set TALAO_API_KEY.")
        if args.model not in (None, "none"):
            raise SystemExit("--api-only never starts a model: start it with the app (scripts\\start.ps1) "
                             "or scripts\\start_llama_server.ps1.")
        model = "none"
        served = create_app(Engine(args.llama_server_url), api_only=True)
    else:
        model = args.model or "auto"
        served = create_app(Engine(args.llama_server_url), bind_host=args.host)

    # Bind the socket here: on Windows SO_REUSEADDR (which uvicorn sets) lets a
    # second server take a port in use while the first keeps the requests.
    family = socket.AF_INET6 if ":" in args.host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    if sys.platform != "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((args.host, args.port))
    except OSError as error:
        sock.close()
        raise SystemExit(f"Port {args.port} is already in use ({error}). Close the other app, "
                         f"or start this one with -Port <another port>.")
    sock.listen(128)
    sock.set_inheritable(True)

    logging.getLogger("uvicorn.access").addFilter(_QuietPolling())
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    if args.api_only:
        print(f"talão API only at http://{shown}:{args.port}/v1 (key required; llama-server: {args.llama_server_url})",
              flush=True)
    else:
        print(f"talão at http://{shown}:{args.port}  (API docs: http://{shown}:{args.port}/docs;"
              f" llama-server: {args.llama_server_url})", flush=True)
    if model != "none":
        threading.Thread(target=start_model, args=(served.state.engine, model), daemon=True).start()
    server = uvicorn.Server(uvicorn.Config(served, log_level="info", access_log=True))
    server.run(sockets=[sock])


def start_model(engine: Engine, choice: str) -> None:
    """Serve a model at start (in llama-server's own window), unless one already is."""
    try:
        started = engine.ensure_model(None if choice == "auto" else choice)
    except ApiError as error:
        print(f"Model not started: {error.message}", flush=True)
        return
    except Exception as error:  # noqa: BLE001 - the app keeps running without a model
        print(f"Model not started: {error}", flush=True)
        return
    if started:
        print(f"Model {started} is being served (llama-server window).", flush=True)


if __name__ == "__main__":
    main()
