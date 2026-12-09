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

The reading itself is in engine.py; nothing here touches the model. Results are
not stored on disk; the page keeps a short archive in the browser.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import uvicorn  # noqa: E402
from fastapi import Depends, FastAPI, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import api_v1  # noqa: E402
from engine import DEFAULT_SERVER_URL, MAX_UPLOAD_BYTES, ApiError, Engine  # noqa: E402
from store import Store, StoreError  # noqa: E402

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


# -- request checks (FastAPI dependencies) --------------------------------------------
def is_local(request: Request) -> bool:
    try:
        return ipaddress.ip_address(request.client.host if request.client else "").is_loopback
    except ValueError:
        return request.client is not None and request.client.host == "testclient"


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
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise error
    body = await request.body()
    if len(body) > limit:
        raise error
    return body


# -- the app ----------------------------------------------------------------------------
API_ONLY_PATHS = ("/v1/", "/docs")


def create_app(engine: Any, web_dir: Path = WEB_DIST, store: Store | None = None, api_only: bool = False) -> FastAPI:
    """The FastAPI app around an engine (Engine, or a stand-in in the tests) and the history.

    api_only serves the public API (/v1, /docs) and nothing else: no page, no history,
    no model switching. That is what a tunnel exposes to the site (site/,
    scripts/tunnel.ps1); it needs TALAO_API_KEY."""
    history = None if api_only else (store or Store())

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
    origins = [origin.strip().rstrip("/") for origin in os.environ.get("TALAO_CORS_ORIGINS", "").split(",")
               if origin.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "OPTIONS"],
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
            # The photos set their own (a reading's photo never changes).
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    # Errors: /v1 answers {"error": {"code", "message"}}; the page gets its Portuguese text.
    def v1_error(error: api_v1.RequestError) -> JSONResponse:
        return JSONResponse(error.body(), status_code=int(error.status))

    @app.exception_handler(api_v1.RequestError)
    async def request_error(request: Request, error: api_v1.RequestError) -> JSONResponse:
        return v1_error(error)

    @app.exception_handler(ApiError)
    async def engine_error(request: Request, error: ApiError) -> JSONResponse:
        if request.url.path.startswith("/v1/"):
            return v1_error(api_v1.RequestError(error.code if error.code in api_v1.ERRORS else "internal"))
        return JSONResponse({"error": error.message}, status_code=int(error.status))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/v1/"):
            return v1_error(api_v1.RequestError("bad_request"))
        return JSONResponse({"error": "Pedido inválido."}, status_code=400)

    @app.exception_handler(ValueError)  # also JSONDecodeError: an unreadable body or option
    async def bad_request(request: Request, error: ValueError) -> JSONResponse:
        if request.url.path.startswith("/v1/"):
            return v1_error(api_v1.RequestError("bad_request"))
        return JSONResponse({"error": "Pedido inválido."}, status_code=400)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # Starlette also logs the traceback (uvicorn's error log) after this answer.
        if request.url.path.startswith("/v1/"):
            return v1_error(api_v1.RequestError("internal"))
        return JSONResponse({"error": f"Erro ao ler a fatura: {error}"}, status_code=500)

    # -- the page's own routes ---------------------------------------------------------
    @app.get("/api/status", include_in_schema=False)
    def page_status(request: Request) -> dict[str, Any]:
        return {**engine.status(), "can_switch": is_local(request)}

    @app.post("/api/extract", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def page_extract(request: Request, items: str = "1") -> dict[str, Any]:
        body = await read_body(request, MAX_UPLOAD_BYTES,
                               ApiError(413, "A imagem tem mais de 25 MB.", "too_large"))
        if not body:
            raise ApiError(400, "Não recebi nenhuma imagem.", "no_image")
        return await run_in_threadpool(engine.extract, body, items != "0")

    @app.post("/api/model", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def page_switch_model(request: Request) -> dict[str, Any]:
        if not is_local(request):
            raise ApiError(403, "Só este computador pode trocar de modelo.", "forbidden")
        if not (request.headers.get("content-type") or "").startswith("application/json"):
            raise ApiError(400, "Pedido inválido.", "bad_request")
        payload = await request.json()
        model_id = str(payload.get("id", "")) if isinstance(payload, dict) else ""
        return await run_in_threadpool(engine.switch, model_id)

    # -- the history (the page's own; same-origin writes) --------------------------------
    def filters(q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> dict[str, str]:
        return {"q": q, "category": category, "date_from": date_from, "date_to": date_to}

    @app.get("/api/readings", include_in_schema=False)
    def list_readings(q: str = "", category: str = "", date_from: str = "", date_to: str = "",
                      sort: str = "date", order: str = "desc", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        return history.search(q, category, date_from, date_to, sort, order, limit, offset)

    @app.get("/api/readings/export.csv", include_in_schema=False)
    def export_csv(items: int = 0, q: str = "", category: str = "", date_from: str = "", date_to: str = "") -> Response:
        readings = history.all(**filters(q, category, date_from, date_to), sort="date", order="asc")
        name = "talao-artigos.csv" if items else "talao-faturas.csv"
        return Response(Store.to_csv(readings, with_items=bool(items)), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/readings/export.json", include_in_schema=False)
    def export_json() -> Response:
        readings = history.all(sort="read_at", order="asc")
        body = json.dumps({"exported_at": readings and readings[-1]["when"], "readings": readings},
                          ensure_ascii=False, indent=2)
        return Response(body, media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="talao-historico.json"'})

    @app.get("/api/readings/duplicates", include_in_schema=False)
    def count_duplicates() -> dict[str, Any]:
        """Readings the lists leave out because that invoice is already in the history."""
        return {"count": history.duplicates()}

    @app.delete("/api/readings/duplicates", include_in_schema=False, dependencies=[Depends(same_origin)])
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
        return Response(photo, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/readings", include_in_schema=False, dependencies=[Depends(same_origin)])
    async def save_reading(request: Request) -> dict[str, Any]:
        await read_body(request, 20 * 1024 * 1024, ApiError(413, "A fatura é demasiado grande para guardar.", "too_large"))
        try:
            return await run_in_threadpool(history.save, await request.json())
        except StoreError as error:
            raise ApiError(400, str(error), "bad_request") from error

    @app.delete("/api/readings/{reading_id}", include_in_schema=False, dependencies=[Depends(same_origin)])
    def delete_reading(reading_id: str) -> dict[str, Any]:
        if not history.delete(reading_id):
            raise ApiError(404, "Essa fatura não está no histórico.", "not_found")
        return {"deleted": 1}

    @app.delete("/api/readings", include_in_schema=False, dependencies=[Depends(same_origin)])
    def delete_all_readings(confirm: int = 0) -> dict[str, Any]:
        if confirm != 1:
            raise ApiError(400, "Para apagar tudo, confirma (confirm=1).", "bad_request")
        return {"deleted": history.delete_all()}

    @app.get("/api/stats", include_in_schema=False)
    def stats(date_from: str = "", date_to: str = "") -> dict[str, Any]:
        return history.stats(date_from, date_to)

    @app.get("/api/storage", include_in_schema=False)
    def storage() -> dict[str, Any]:
        size = history.path.stat().st_size if history.path.exists() else 0
        return {"path": str(history.path), "bytes": size, "readings": history.search(limit=1)["total"]}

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
                          "`{\"image_base64\": ...}`. A reading takes 5-25 s; set client timeouts to minutes.",
              openapi_extra=api_v1.EXTRACT_OPENAPI,
              responses=api_v1.error_responses("no_image", "bad_request", "unauthorized", "too_large",
                                               "unsupported_image", "unknown_model", "model_server_down",
                                               "switching_model", "internal"))
    async def extract(request: Request) -> dict[str, Any]:
        body = await read_body(request, MAX_V1_BODY, api_v1.RequestError("too_large"))
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        image, options = api_v1.parse_extract_request(path, request.headers, body)
        if len(image) > MAX_UPLOAD_BYTES:
            raise api_v1.RequestError("too_large")
        result = await run_in_threadpool(engine.extract, image, options["items"])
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


app = create_app(Engine(os.environ.get("TALAO_LLAMA_SERVER_URL", DEFAULT_SERVER_URL)))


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
    parser.add_argument("--llama-server-url", default=DEFAULT_SERVER_URL)
    parser.add_argument("--api-only", action="store_true",
                        help="Serve only the API (/v1), for a tunnel to the site; needs TALAO_API_KEY.")
    parser.add_argument("--model", default="auto",
                        help="Model to serve at start when none is: 'auto' (the one used last, V21 the first "
                             "time), a model id (v21, v23b2, ...), or 'none'.")
    args = parser.parse_args()
    if args.api_only:
        if not api_v1.api_key():
            raise SystemExit("--api-only needs a key: set TALAO_API_KEY.")
        served = create_app(Engine(args.llama_server_url), api_only=True)
    else:
        served = app if args.llama_server_url == DEFAULT_SERVER_URL else create_app(Engine(args.llama_server_url))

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
    if args.model != "none":
        threading.Thread(target=start_model, args=(served.state.engine, args.model), daemon=True).start()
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
