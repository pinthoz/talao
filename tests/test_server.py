"""The FastAPI app with a stand-in engine: routes, errors, access rules, the schema."""
import asyncio
import base64
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# The app's data in a temporary folder, never data/ (the real history).
os.environ["TALAO_DATA"] = str(Path(tempfile.gettempdir()) / "talao-tests")
APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from starlette.requests import ClientDisconnect  # noqa: E402

import server  # noqa: E402
from engine import ApiError  # noqa: E402
from llama_server_client import ReadingCancelled  # noqa: E402
from store import Store  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0fake"


def local_client(app, base_url="http://localhost", **options):
    """The page as this computer opens it (the app refuses Host names it does not know)."""
    return TestClient(app, base_url=base_url, **options)


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.fail_with = None

    def status(self):
        return {"server_running": True, "served": "v21", "switching": None, "busy": False,
                "models": [{"id": "v21", "name": "V21", "note": "em produção", "available": True},
                           {"id": "v22", "name": "V22", "note": "experiência", "available": False}]}

    def extract(self, image, with_items, cancel=None):
        self.calls.append((image, with_items))
        if self.fail_with:
            raise self.fail_with
        return {
            "model": {"id": "v21", "name": "V21"},
            "fields": {"company": "cp", "nif_seller": "500498601", "total": "74,15", "iva_amount": "", "date": "2018-11-08"},
            "nif_valid": {"nif_seller": True, "nif_buyer": None},
            "items": [{"description": "passe", "quantity": "1", "amount": "74,15", "category": "transportes",
                       "section": ""}] if with_items else None,
            "items_check": {"items_sum": "74,15", "matches_total": True} if with_items else None,
            "receipt_category": "transportes" if with_items else None,
            "rotation": 0, "orientation": {"method": "none"},
            "seconds": {"orientation": 0.1, "fields": 5.0, "total": 6.0},
        }

    def switch(self, model_id):
        self.calls.append(("switch", model_id))
        return self.status()


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        # a stand-in for web/dist (the React build)
        self.web = tempfile.TemporaryDirectory()
        web = Path(self.web.name)
        (web / "assets").mkdir()
        (web / "index.html").write_text("<!doctype html><title>talão</title><div id=root></div>", encoding="utf-8")
        (web / "assets" / "index-abc.js").write_text("console.log(1)", encoding="utf-8")
        (web / "logo.png").write_bytes(b"png")
        self.store = Store(web / "talao.db")
        self.client = local_client(server.create_app(self.engine, web_dir=web, store=self.store))

    def tearDown(self):
        self.store._db.close()
        self.web.cleanup()

    # -- the page ----------------------------------------------------------------------
    def test_page_and_static_files(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("talão", page.text)
        self.assertEqual(self.client.get("/assets/index-abc.js").status_code, 200)
        self.assertEqual(self.client.get("/logo.png").content, b"png")
        # the app's own routes load the page, so a reload on /historico works
        self.assertIn("talão", self.client.get("/historico").text)
        self.assertEqual(self.client.get("/api/nothing").status_code, 404)
        self.assertEqual(self.client.get("/../app/server.py").status_code in (200, 404), True)

    def test_without_a_build_the_page_says_how_to_make_it(self):
        with tempfile.TemporaryDirectory() as empty:
            client = local_client(server.create_app(self.engine, web_dir=Path(empty), store=self.store))
            response = client.get("/")
            self.assertEqual(response.status_code, 503)
            self.assertIn("npm run build", response.text)
            self.assertEqual(client.get("/v1/health").status_code, 200)

    def test_page_extract_and_status(self):
        status = self.client.get("/api/status").json()
        self.assertEqual(status["served"], "v21")
        self.assertTrue(status["can_switch"])
        result = self.client.post("/api/extract?items=0", content=JPEG, headers={"Content-Type": "image/jpeg"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.engine.calls[-1], (JPEG, False))
        self.assertEqual(result.headers["cache-control"], "no-store")

    def test_page_routes_refuse_other_sites(self):
        response = self.client.post("/api/model", json={"id": "v21"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "Pedido de outro site recusado."})
        ok = self.client.post("/api/model", json={"id": "v22"}, headers={"Origin": "http://localhost"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.engine.calls[-1], ("switch", "v22"))

    def test_page_errors_stay_in_portuguese(self):
        self.engine.fail_with = ApiError(503, "O servidor do modelo não está a correr.", "model_server_down")
        response = self.client.post("/api/extract", content=JPEG)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "O servidor do modelo não está a correr."})

    # -- the API -----------------------------------------------------------------------
    def test_health_and_models(self):
        self.assertEqual(self.client.get("/v1/health").json()["model_server"], "up")
        models = self.client.get("/v1/models").json()
        self.assertEqual(models["served"], "v21")
        self.assertEqual([m["served"] for m in models["models"]], [True, False])

    def test_extract_three_ways(self):
        raw = self.client.post("/v1/extract", content=JPEG, headers={"Content-Type": "image/jpeg"})
        form = self.client.post("/v1/extract", files={"image": ("f.jpg", JPEG, "image/jpeg")}, data={"items": "false"})
        as_json = self.client.post("/v1/extract", json={"image_base64": base64.b64encode(JPEG).decode()})
        for response in (raw, form, as_json):
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["values"]["total"], 74.15)
        self.assertEqual(raw.json()["items"][0]["amount_value"], 74.15)
        self.assertIsNone(form.json()["items"])
        self.assertEqual([call[1] for call in self.engine.calls], [True, False, True])

    def test_v1_errors_are_coded(self):
        self.assertEqual(self.client.post("/v1/extract", json={}).json()["error"]["code"], "no_image")
        self.assertEqual(self.client.get("/v1/nothing").json()["error"]["code"], "not_found")
        self.engine.fail_with = ApiError(415, "Não consegui abrir esta imagem.", "unsupported_image")
        response = self.client.post("/v1/extract", content=b"x", headers={"Content-Type": "image/jpeg"})
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.json()["error"]["code"], "unsupported_image")
        # Starlette re-raises an unexpected error after answering (for the log); the answer is what counts.
        quiet = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store), raise_server_exceptions=False)
        # A bug inside is a logged 500, never a quiet 400, even when it is a ValueError.
        for failure in (RuntimeError("boom"), ValueError("bug")):
            self.engine.fail_with = failure
            with self.assertLogs("talao", "ERROR") as logged:
                response = quiet.post("/v1/extract", content=b"x", headers={"Content-Type": "image/jpeg"})
                page = quiet.post("/api/extract", content=b"x")
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.json()["error"]["code"], "internal")
            self.assertEqual(page.status_code, 500)
            self.assertIn("Traceback", logged.output[0])

    def test_model_server_failures_are_503(self):
        from llama_server_client import LlamaServerError

        for failure in (LlamaServerError("Cannot reach llama-server"), ConnectionRefusedError(), TimeoutError()):
            self.engine.fail_with = failure
            with self.assertLogs("talao", "WARNING"):
                response = self.client.post("/v1/extract", content=JPEG)
                page = self.client.post("/api/extract", content=JPEG)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "model_server_down")
            self.assertEqual(page.status_code, 503)
            self.assertIn("servidor do modelo", page.json()["error"])

    def test_bad_bodies_are_the_callers_error(self):
        response = self.client.post("/api/readings", content=b"{not json", headers={"Origin": "http://localhost"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/api/model", content=b"\xff\xfe", headers={"Content-Type": "application/json"}
                                          ).status_code, 400)
        self.assertEqual(self.client.post("/api/readings", json={"id": "x"}).status_code, 400)  # no fields
        bad_json = self.client.post("/v1/extract", content=b"\xff{", headers={"Content-Type": "application/json"})
        self.assertEqual(bad_json.json()["error"]["code"], "bad_request")

    def test_page_extract_items_option(self):
        for value, expected in (("0", False), ("false", False), ("no", False), ("1", True), ("true", True), ("yes", True)):
            self.assertEqual(self.client.post(f"/api/extract?items={value}", content=JPEG).status_code, 200)
            self.assertEqual(self.engine.calls[-1], (JPEG, expected), value)
        response = self.client.post("/api/extract?items=maybe", content=JPEG)
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

    def test_too_large(self):
        response = self.client.post("/v1/extract", content=b"x" * (server.MAX_V1_BODY + 1),
                                    headers={"Content-Type": "image/jpeg"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "too_large")

    def test_too_large_without_a_content_length(self):
        def chunks():  # chunked: no Content-Length to check first
            for _ in range(50):
                yield b"x" * 100

        with mock.patch.object(server, "MAX_V1_BODY", 1000), mock.patch.object(server, "MAX_SAVE_BODY", 1000):
            response = self.client.post("/v1/extract", content=chunks(), headers={"Content-Type": "image/jpeg"})
            self.assertEqual(response.status_code, 413)
            self.assertEqual(response.json()["error"]["code"], "too_large")
            response = self.client.post("/api/readings", content=chunks(), headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 413)
        self.assertEqual(self.engine.calls, [])

    @staticmethod
    def png(width, height):
        """A PNG's signature and header claiming this size (no pixels needed to read it)."""
        import struct
        import zlib

        header = b"IHDR" + struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + header + struct.pack(">I", zlib.crc32(header))
                + b"\x00\x00\x00\x00IEND\xaeB`\x82")

    def test_decompression_bombs_are_refused(self):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for width, height in ((8000, 6000), (30000, 30000)):  # 48 MP; 900 MP (PIL's own bomb error)
                response = self.client.post("/v1/extract", content=self.png(width, height),
                                            headers={"Content-Type": "image/png"})
                self.assertEqual(response.status_code, 413, (width, height))
                self.assertEqual(response.json()["error"]["code"], "too_large")
                page = self.client.post("/api/extract", content=self.png(width, height))
                self.assertEqual(page.status_code, 413)
                self.assertIn("megapíxeis", page.json()["error"])
        self.assertEqual(self.engine.calls, [])
        self.assertEqual(self.client.post("/v1/extract", content=self.png(4000, 3000)).status_code, 200)

    def test_too_many_readings_at_once(self):
        app = server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store)
        client = local_client(app)
        app.state.readings.active = app.state.readings.limit  # every slot taken
        response = client.post("/v1/extract", content=JPEG)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "busy")
        page = client.post("/api/extract", content=JPEG)
        self.assertEqual(page.status_code, 503)
        self.assertEqual(page.json(), {"error": "O modelo está ocupado; tenta daqui a pouco."})
        self.assertEqual(self.engine.calls, [])
        app.state.readings.active = 0
        self.assertEqual(client.post("/v1/extract", content=JPEG).status_code, 200)
        self.engine.fail_with = ApiError(415, "Não consegui abrir esta imagem.", "unsupported_image")
        client.post("/v1/extract", content=JPEG)
        self.assertEqual(app.state.readings.active, 0)  # given back after an error too

    def test_only_jpeg_png_and_webp_headers_are_read(self):
        def encoded(format):
            buffer = io.BytesIO()
            Image.new("RGB", (40, 30)).save(buffer, format=format)
            return buffer.getvalue()

        for format in ("BMP", "TIFF", "GIF"):  # not parsed here; the engine answers 415
            self.assertIsNone(server.image_pixels(encoded(format)), format)
        for format in ("JPEG", "PNG", "WEBP"):
            self.assertEqual(server.image_pixels(encoded(format)), 1200, format)

    def test_a_client_that_left_gets_a_quiet_499(self):
        quiet = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store),
                             raise_server_exceptions=False)
        for failure in (ReadingCancelled(), ClientDisconnect()):
            self.engine.fail_with = failure
            with self.assertNoLogs("talao"):
                self.assertEqual(quiet.post("/v1/extract", content=JPEG).status_code, 499)
                self.assertEqual(quiet.post("/api/extract", content=JPEG).status_code, 499)

    def test_a_reading_is_cancelled_when_its_client_leaves(self):
        seen = []

        class Waiting(FakeEngine):
            def extract(self, image, with_items, cancel=None):
                seen.append(cancel.wait(5))  # set by the server once the client is gone
                return super().extract(image, with_items)

        app = server.create_app(Waiting(), web_dir=Path(self.web.name), store=self.store)
        sent = []

        async def call(path):
            body = [{"type": "http.request", "body": JPEG, "more_body": False}]

            async def receive():
                if body:
                    return body.pop()
                await asyncio.sleep(0.2)  # the client gives up
                return {"type": "http.disconnect"}

            async def send(message):
                sent.append(message)

            scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                     "scheme": "http", "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
                     "headers": [(b"host", b"localhost"), (b"content-type", b"image/jpeg")],
                     "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8790)}
            await app(scope, receive, send)

        for path in ("/v1/extract", "/api/extract"):
            asyncio.run(call(path))
        self.assertEqual(seen, [True, True])
        self.assertEqual(app.state.readings.active, 0)

    # -- access ------------------------------------------------------------------------
    def test_unknown_hosts_are_refused(self):
        # DNS rebinding: a site whose name now points at 127.0.0.1 sends its own Host
        evil = local_client(self.client.app, base_url="http://evil.example:8790")
        for path in ("/", "/api/readings", "/api/status", "/v1/health"):
            self.assertEqual(evil.get(path).status_code, 403, path)
        self.assertEqual(evil.post("/v1/extract", content=JPEG).json()["error"]["code"], "forbidden")
        for base in ("http://127.0.0.1:8790", "http://[::1]:8790", "http://localhost:5173"):
            self.assertEqual(local_client(self.client.app, base_url=base).get("/api/readings").status_code, 200, base)
        # the API-only server sits behind the tunnel's own name, with a key
        api = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), api_only=True),
                           base_url="https://abc.trycloudflare.com")
        self.assertEqual(api.get("/v1/health").status_code, 200)

    def test_allowed_hosts(self):
        with mock.patch.object(server, "machine_addresses", return_value={"192.168.1.20"}), \
                mock.patch.object(server.socket, "gethostname", return_value="Desk"), \
                mock.patch.object(server.socket, "getfqdn", return_value="desk.lan"):
            local = server.allowed_hosts("127.0.0.1")
            network = server.allowed_hosts("0.0.0.0")
        self.assertIn("192.168.1.20", local)  # the Vite dev server forwards a phone's Host
        self.assertNotIn("desk", local)
        self.assertTrue({"localhost", "127.0.0.1", "::1", "192.168.1.20", "desk", "desk.local", "desk.lan"} <= network)
        self.assertEqual(server._host_name("[::1]:8790"), "::1")
        self.assertEqual(server._host_name("LocalHost:5173"), "localhost")

    def test_only_this_computer_switches_models_or_deletes_everything(self):
        app = server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store, hosts=["192.168.1.20"])
        lan = local_client(app, base_url="http://192.168.1.20:8790")  # a phone, or the dev server forwarding one
        self.assertFalse(lan.get("/api/status").json()["can_switch"])
        self.assertEqual(lan.post("/api/model", json={"id": "v22"}).status_code, 403)
        self.assertEqual(lan.delete("/api/readings?confirm=1").status_code, 403)
        self.assertEqual(lan.delete("/api/readings/duplicates?confirm=1").status_code, 403)
        self.assertEqual(lan.get("/api/readings").status_code, 200)  # reading the history is fine
        self.assertEqual(self.client.delete("/api/readings?confirm=1").json(), {"deleted": 0})
        self.assertEqual(self.client.delete("/api/readings/duplicates?confirm=1").json(), {"deleted": 0})

    def test_api_key(self):
        with mock.patch.dict(os.environ, {"TALAO_API_KEY": "s3cret"}):
            self.assertEqual(self.client.post("/v1/extract", content=JPEG).status_code, 401)
            self.assertEqual(self.client.get("/v1/models").json()["error"]["code"], "unauthorized")
            ok = self.client.post("/v1/extract", content=JPEG, headers={"Authorization": "Bearer s3cret"})
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(self.client.get("/v1/health").json()["api_key_required"])

    def test_api_only_never_opens_the_history(self):
        with mock.patch.object(server, "Store", side_effect=AssertionError("the history was opened")):
            app = server.create_app(self.engine, web_dir=Path(self.web.name), api_only=True)
            client = local_client(app)
            self.assertEqual(client.get("/v1/health").status_code, 200)
            self.assertEqual(client.post("/v1/extract", content=JPEG).status_code, 200)
        # and fewer readings wait behind the tunnel (the site gives up after 55 s)
        self.assertEqual(app.state.readings.limit, server.MAX_READINGS_API_ONLY)
        if "TALAO_MAX_READINGS" not in os.environ:
            self.assertEqual((server.MAX_READINGS_API_ONLY, server.MAX_READINGS), (6, 12))

    def test_importing_the_server_opens_nothing(self):
        # The API-only server starts while the main app may hold the history's write lock.
        with tempfile.TemporaryDirectory() as data:
            result = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import server",
                                     str(APP)], env={**os.environ, "TALAO_DATA": data},
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(os.listdir(data), [])

    def test_api_only(self):
        # what a tunnel exposes to the site: the API, never the page or the history
        client = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), api_only=True))
        with mock.patch.dict(os.environ, {"TALAO_API_KEY": "s3cret"}):
            for path in ("/", "/historico", "/api/readings", "/api/status", "/api/storage", "/assets/x.js"):
                response = client.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertEqual(response.json()["error"]["code"], "not_found")
            self.assertEqual(client.post("/api/extract", content=JPEG).status_code, 404)
            self.assertEqual(client.post("/api/model", json={"id": "v21"}).status_code, 404)
            self.assertEqual(client.get("/v1/health").status_code, 200)
            self.assertEqual(client.post("/v1/extract", content=JPEG).status_code, 401)
            ok = client.post("/v1/extract", content=JPEG, headers={"Authorization": "Bearer s3cret"})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(client.get("/v1/openapi.json").status_code, 200)

    def test_cors(self):
        with mock.patch.dict(os.environ, {"TALAO_CORS_ORIGINS": "http://localhost:3000"}):
            client = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store))
        allowed = client.options("/v1/extract", headers={"Origin": "http://localhost:3000",
                                                          "Access-Control-Request-Method": "POST"})
        self.assertEqual(allowed.headers.get("access-control-allow-origin"), "http://localhost:3000")
        other = client.options("/v1/extract", headers={"Origin": "https://evil.example",
                                                        "Access-Control-Request-Method": "POST"})
        self.assertIsNone(other.headers.get("access-control-allow-origin"))

    def test_cors_is_for_the_api_only(self):
        with mock.patch.dict(os.environ, {"TALAO_CORS_ORIGINS": "*"}):
            client = local_client(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store))
        origin = {"Origin": "https://any.example"}
        self.assertEqual(client.get("/v1/health", headers=origin).headers.get("access-control-allow-origin"), "*")
        for path in ("/api/readings", "/api/readings/export.json", "/api/stats"):
            response = client.get(path, headers=origin)
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.headers.get("access-control-allow-origin"), path)
        preflight = client.options("/api/readings", headers={**origin, "Access-Control-Request-Method": "DELETE"})
        self.assertIsNone(preflight.headers.get("access-control-allow-origin"))

    def test_history_routes(self):
        same = {"Origin": "http://localhost"}
        reading = {"id": "r1", "when": "2026-12-01T10:00:00Z", "name": "f.jpg", "model": {"id": "v21", "name": "V21"},
                   "fields": {"company": "cp", "total": "74,15", "date": "2018-11-08"}, "items": None,
                   "receipt_category": "transportes", "thumb": "", "photo_base64": base64.b64encode(b"jpg").decode()}
        self.assertEqual(self.client.post("/api/readings", json=reading, headers={"Origin": "https://evil.example"}).status_code, 403)
        saved = self.client.post("/api/readings", json=reading, headers=same).json()
        self.assertTrue(saved["has_photo"])
        listed = self.client.get("/api/readings?q=cp").json()
        self.assertEqual(listed["total"], 1)
        photo = self.client.get("/api/readings/r1/photo")
        self.assertEqual(photo.content, b"jpg")
        self.assertEqual(photo.headers["cache-control"], "private, max-age=86400")
        self.assertEqual(photo.headers["content-security-policy"], "default-src 'none'")
        self.assertEqual(photo.headers["x-content-type-options"], "nosniff")
        self.assertEqual(self.client.get("/api/readings/r1").headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/api/stats").json()["total"], 74.15)
        csv = self.client.get("/api/readings/export.csv")
        self.assertIn("attachment", csv.headers["content-disposition"])
        self.assertIn("cp;", csv.text)
        self.assertEqual(self.client.get("/api/readings/export.json").json()["readings"][0]["id"], "r1")
        self.assertEqual(self.client.get("/api/storage").json()["readings"], 1)
        self.assertEqual(self.client.delete("/api/readings", headers=same).status_code, 400)  # needs confirm=1
        self.assertEqual(self.client.delete("/api/readings/r1", headers=same).json(), {"deleted": 1})
        self.assertEqual(self.client.get("/api/readings/r1").status_code, 404)

    def test_thumbnails_are_served_apart(self):
        thumb_bytes = b"\xff\xd8thumb"
        thumb = "data:image/jpeg;base64," + base64.b64encode(thumb_bytes).decode()
        reading = {"id": "r1", "when": "2026-12-01T10:00:00Z", "name": "f.jpg", "fields": {"company": "cp"},
                   "thumb": thumb, "photo_base64": base64.b64encode(b"jpg").decode()}
        self.client.post("/api/readings", json=reading)
        self.client.post("/api/readings", json={**reading, "id": "r2", "thumb": "", "photo_base64": None})
        rows = {row["id"]: row for row in self.client.get("/api/readings").json()["readings"]}
        self.assertEqual((rows["r1"]["thumb"], rows["r1"]["has_thumb"]), ("", True))
        self.assertEqual((rows["r2"]["thumb"], rows["r2"]["has_thumb"]), ("", False))
        self.assertEqual(self.client.get("/api/readings/r1").json()["thumb"], thumb)  # one reading keeps it
        served = self.client.get("/api/readings/r1/thumb")
        self.assertEqual(served.content, thumb_bytes)
        self.assertEqual(served.headers["content-type"], "image/jpeg")
        self.assertEqual(served.headers["cache-control"], "private, max-age=86400")
        self.assertEqual(served.headers["content-security-policy"], "default-src 'none'")
        self.assertEqual(served.headers["x-content-type-options"], "nosniff")
        self.assertEqual(self.client.get("/api/readings/r2/thumb").status_code, 404)
        self.assertEqual(self.client.get("/api/readings/nope/thumb").status_code, 404)
        exported = self.client.get("/api/readings/export.json").text
        self.assertNotIn("thumb\":", exported.replace("has_thumb", ""))
        self.assertNotIn("photo_base64", exported)
        self.assertNotIn(base64.b64encode(thumb_bytes).decode(), self.client.get("/api/readings/export.csv").text)

    def test_svg_thumbnails_are_refused(self):
        svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload='alert(1)'/>").decode()
        self.assertIsNone(server.decode_data_url(svg))
        self.assertEqual(server.decode_data_url("data:image/png;base64,AAAA"), ("image/png", b"\x00\x00\x00"))
        reading = {"id": "r1", "when": "2026-12-01T10:00:00Z", "fields": {"company": "cp"}, "thumb": svg}
        self.assertEqual(self.client.post("/api/readings", json=reading).status_code, 400)
        # one already in the history (saved by an older version) is never served
        self.client.post("/api/readings", json={**reading, "thumb": ""})
        self.store._db.execute("INSERT INTO photos (id, thumb) VALUES ('r1', ?)", (svg,))
        self.assertEqual(self.client.get("/api/readings/r1/thumb").status_code, 404)

    def test_empty_json_export(self):
        exported = self.client.get("/api/readings/export.json").json()
        self.assertEqual(exported["readings"], [])
        self.assertIsInstance(exported["exported_at"], str)

    def test_openapi_lists_only_the_api(self):
        spec = self.client.get("/v1/openapi.json").json()
        self.assertEqual(set(spec["paths"]), {"/v1/health", "/v1/models", "/v1/extract"})
        body = spec["paths"]["/v1/extract"]["post"]["requestBody"]["content"]
        self.assertIn("multipart/form-data", body)
        self.assertIn("application/json", body)
        self.assertIn("Invoice", spec["components"]["schemas"])
        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("talão · API", docs.text)  # the documentation page, not the Swagger UI
        self.assertIn("swagger", self.client.get("/docs/swagger").text.lower())


if __name__ == "__main__":
    unittest.main()
