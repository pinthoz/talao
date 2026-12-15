"""Engine.extract end to end with a scripted llama-server model (no server, no GPU)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
# The app's data in a temporary folder, never data/ (the last model, the history).
os.environ["TALAO_DATA"] = str(Path(tempfile.gettempdir()) / "talao-tests")
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "src"))

import engine  # noqa: E402
from invoice_items import ITEMS_USER_PROMPT  # noqa: E402
from llama_server_client import HF_IMAGE_PLACEHOLDER, Completion, LlamaServerModel, ReadingCancelled  # noqa: E402
from qwen_invoice_utils import SINGLE_PASS_USER_PROMPT_V3  # noqa: E402

FIELDS = {"company": "Pingo Doce", "nif_seller": "500829993", "nif_buyer": "Consumidor Final",
          "invoice_number": "FS 1/23", "date": "01/05/2024", "total": "3,50", "iva_amount": "0,20",
          "iva_rows": [{"rate": "6", "base": "3,30", "iva": "0,20"}], "address": "Rua A"}
ITEMS = {"items": [{"descricao": "PAO", "secao": "", "quantidade": "1", "valor": "1,50"},
                   {"descricao": "LEITE", "secao": "", "quantidade": "2", "valor": "2,00"}]}


class FakeProcessor:
    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=True):
        content = messages[-1]["content"]
        image = HF_IMAGE_PLACEHOLDER if any(part.get("type") == "image" for part in content) else ""
        return image + content[-1]["text"]


class FakeServer(LlamaServerModel):
    """The main reading, the items and the categories, from fixed answers."""

    def __init__(self, fields=None, items=None, *, items_cut=False):
        super().__init__("http://fake", props={"media_marker": "<m>", "total_slots": 4})
        self.fields, self.items, self.items_cut = fields or FIELDS, items or ITEMS, items_cut
        self.calls: list[tuple[str, tuple[int, int] | None, int]] = []
        self.lock = threading.Lock()

    def generate(self, processor, prompt, image, max_new_tokens, **kwargs):
        if ITEMS_USER_PROMPT in prompt:
            task, answer = "items", json.dumps(self.items)
            if self.items_cut:
                answer = Completion(answer[:-30], stop_type="limit", hit_token_limit=True)
        elif SINGLE_PASS_USER_PROMPT_V3 in prompt:
            task, answer = "main", json.dumps(self.fields)
        else:
            task, answer = "other", "{}"
        with self.lock:
            self.calls.append((task, image.size, max_new_tokens))
        return answer

    def generate_text_only(self, prompt, max_new_tokens, **kwargs):
        with self.lock:
            self.calls.append(("categories", None, max_new_tokens))
        return json.dumps({"categorias": ["alimentação"] * len(self.items["items"])})

    def count(self, task: str) -> int:
        return sum(1 for name, _, _ in self.calls if name == task)


def photo(size=(600, 900), mode="RGB", format="PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, "white").save(buffer, format=format)
    return buffer.getvalue()


class EngineExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = engine.Engine("http://fake")
        served = engine.MODELS[0]["gguf_path"].name
        for target, value in (("llama_server_available", True), ("llama_server_model_file", served),
                              ("model_available", True)):
            patcher = mock.patch.object(engine, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(engine.Engine, "_classifier", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_with(self, server: FakeServer, data: bytes, with_items: bool = True) -> dict[str, Any]:
        with mock.patch.object(engine.Engine, "_runtime", return_value=(server, FakeProcessor())):
            return self.engine.extract(data, with_items)

    def test_portrait_reading(self) -> None:
        server = FakeServer()
        result = self.run_with(server, photo())
        fields = result["fields"]
        self.assertEqual(fields["date"], "2024-05-01")          # normalised
        self.assertEqual(fields["nif_buyer"], "")               # "Consumidor Final" is no buyer
        self.assertEqual(fields["total"], "3,50")
        self.assertEqual(result["nif_valid"], {"nif_seller": True, "nif_buyer": None})
        self.assertEqual([item["description"] for item in result["items"]], ["PAO", "LEITE"])
        self.assertTrue(result["items_check"]["matches_total"])
        self.assertEqual(result["receipt_category"], "alimentação")
        self.assertEqual(result["truncated"], {"fields": False, "items": False})
        self.assertEqual((server.count("main"), server.count("items"), server.count("categories")), (1, 1, 1))
        self.assertEqual(server.count("other"), 0)  # no re-read
        self.assertEqual(result["orientation"]["method"], "none")

    def test_without_items(self) -> None:
        server = FakeServer()
        result = self.run_with(server, photo(), with_items=False)
        self.assertIsNone(result["items"])
        self.assertIsNone(result["truncated"]["items"])
        self.assertEqual(server.count("items"), 0)

    def test_unsure_landscape_reuses_the_winning_probe(self) -> None:
        server = FakeServer()
        result = self.run_with(server, photo((900, 600)))
        self.assertEqual(result["orientation"]["method"], "model")
        self.assertEqual(result["rotation"], 90)  # equal scores keep 90
        # Two probes, and no third reading of the winner.
        self.assertEqual(server.count("main"), 2)
        sizes = {size for task, size, _ in server.calls if task in ("main", "items")}
        self.assertEqual(sizes, {(600, 900)})  # upright, and the items read the same image

    def test_cut_items_are_kept_and_flagged(self) -> None:
        server = FakeServer(items_cut=True)
        result = self.run_with(server, photo())
        self.assertTrue(result["truncated"]["items"])
        self.assertEqual([item["description"] for item in result["items"]], ["PAO"])

    def test_tall_receipts_get_a_larger_items_budget(self) -> None:
        server = FakeServer()
        self.run_with(server, photo((300, 1500)))
        budget = next(tokens for task, _, tokens in server.calls if task == "items")
        self.assertGreater(budget, 1536)
        server = FakeServer()
        self.run_with(server, photo((600, 900)))
        self.assertEqual(next(tokens for task, _, tokens in server.calls if task == "items"), 1536)

    def test_bad_and_oversized_images(self) -> None:
        with self.assertRaises(engine.ApiError) as raised:
            self.run_with(FakeServer(), b"not an image")
        self.assertEqual((raised.exception.status, raised.exception.code), (415, "unsupported_image"))
        with mock.patch.object(engine, "MAX_IMAGE_PIXELS", 200_000):
            with self.assertRaises(engine.ApiError) as raised:
                self.run_with(FakeServer(), photo((800, 600), mode="1"))
            self.assertEqual((raised.exception.status, raised.exception.code), (413, "too_large"))
            # A JPEG that large is decoded smaller instead (PIL's draft).
            with mock.patch.object(engine, "DECODED_PIXELS", 100_000):
                server = FakeServer()
                result = self.run_with(server, photo((800, 600), format="JPEG"))
            self.assertEqual(result["fields"]["total"], "3,50")
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000):
            with self.assertRaises(engine.ApiError) as raised:
                self.run_with(FakeServer(), photo((100, 100)))
            self.assertEqual(raised.exception.code, "too_large")
        self.assertEqual(self.engine._active, 0)

    def test_only_jpeg_png_and_webp_are_opened(self) -> None:
        for format in ("BMP", "TIFF", "GIF", "PPM", "TGA"):
            server = FakeServer()
            with self.assertRaises(engine.ApiError) as raised:
                self.run_with(server, photo(format=format))
            self.assertEqual((raised.exception.status, raised.exception.code), (415, "unsupported_image"), format)
            self.assertEqual(server.calls, [])
        for format in ("JPEG", "PNG", "WEBP"):
            self.assertEqual(self.run_with(FakeServer(), photo(format=format))["fields"]["total"], "3,50", format)

    def test_a_cancelled_reading_sends_nothing_more(self) -> None:
        cancel = threading.Event()
        cancel.set()  # the client left before its turn
        server = FakeServer()
        with mock.patch.object(engine.Engine, "_runtime", return_value=(server, FakeProcessor())):
            with self.assertRaises(ReadingCancelled):
                self.engine.extract(photo(), True, cancel)
        self.assertEqual(server.calls, [])
        self.assertEqual(self.engine._active, 0)

    def test_a_failed_field_reading_does_not_wait_for_the_items(self) -> None:
        release = threading.Event()
        cancels = []

        class FailingFields(FakeServer):
            def generate(self, processor, prompt, image, max_new_tokens, **kwargs):
                cancels.append(kwargs["cancel"])
                if ITEMS_USER_PROMPT in prompt:
                    release.wait(10)  # a slow items answer
                    return super().generate(processor, prompt, image, max_new_tokens, **kwargs)
                raise RuntimeError("fields failed")

        started = time.perf_counter()
        with self.assertRaises(RuntimeError):
            self.run_with(FailingFields(), photo())
        self.assertLess(time.perf_counter() - started, 5)
        release.set()
        # the reading's event is set, so the items' next call (if any) is skipped
        self.assertTrue(cancels and all(cancel.is_set() for cancel in cancels))

    def test_exif_orientation_is_applied(self) -> None:
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[0x0112] = 6  # stored turned: shown 90 degrees clockwise
        Image.new("RGB", (900, 600), "white").save(buffer, format="JPEG", exif=exif)
        server = FakeServer()
        result = self.run_with(server, buffer.getvalue())
        self.assertEqual(result["orientation"]["method"], "none")
        self.assertEqual({size for task, size, _ in server.calls if task == "main"}, {(600, 900)})


if __name__ == "__main__":
    unittest.main()
