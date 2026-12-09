"""The FastAPI app with a stand-in engine: routes, errors, access rules, the schema."""
import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
from engine import ApiError  # noqa: E402
from store import Store  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0fake"


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.fail_with = None

    def status(self):
        return {"server_running": True, "served": "v21", "switching": None, "busy": False,
                "models": [{"id": "v21", "name": "V21", "note": "em produção", "available": True},
                           {"id": "v22", "name": "V22", "note": "experiência", "available": False}]}

    def extract(self, image, with_items):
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
        self.client = TestClient(server.create_app(self.engine, web_dir=web, store=self.store))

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
            client = TestClient(server.create_app(self.engine, web_dir=Path(empty), store=self.store))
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
        ok = self.client.post("/api/model", json={"id": "v22"}, headers={"Origin": "http://testserver"})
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
        self.engine.fail_with = RuntimeError("boom")
        # Starlette re-raises an unexpected error after answering (for the log); the answer is what counts.
        quiet = TestClient(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store), raise_server_exceptions=False)
        response = quiet.post("/v1/extract", content=b"x", headers={"Content-Type": "image/jpeg"})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "internal")

    def test_too_large(self):
        response = self.client.post("/v1/extract", content=b"x" * (server.MAX_V1_BODY + 1),
                                    headers={"Content-Type": "image/jpeg"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "too_large")

    def test_api_key(self):
        with mock.patch.dict(os.environ, {"TALAO_API_KEY": "s3cret"}):
            self.assertEqual(self.client.post("/v1/extract", content=JPEG).status_code, 401)
            self.assertEqual(self.client.get("/v1/models").json()["error"]["code"], "unauthorized")
            ok = self.client.post("/v1/extract", content=JPEG, headers={"Authorization": "Bearer s3cret"})
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(self.client.get("/v1/health").json()["api_key_required"])

    def test_api_only(self):
        # what a tunnel exposes to the site: the API, never the page or the history
        client = TestClient(server.create_app(self.engine, web_dir=Path(self.web.name), api_only=True))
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
            client = TestClient(server.create_app(self.engine, web_dir=Path(self.web.name), store=self.store))
        allowed = client.options("/v1/extract", headers={"Origin": "http://localhost:3000",
                                                          "Access-Control-Request-Method": "POST"})
        self.assertEqual(allowed.headers.get("access-control-allow-origin"), "http://localhost:3000")
        other = client.options("/v1/extract", headers={"Origin": "https://evil.example",
                                                        "Access-Control-Request-Method": "POST"})
        self.assertIsNone(other.headers.get("access-control-allow-origin"))

    def test_history_routes(self):
        same = {"Origin": "http://testserver"}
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
