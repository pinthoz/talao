from __future__ import annotations

import base64
import io
import json
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llama_server_client import (  # noqa: E402
    HF_IMAGE_PLACEHOLDER,
    Completion,
    LlamaServerModel,
    ReadingCancelled,
    hit_token_limit,
    llama_server_busy,
    processor_image_size,
)
from predict_qwen3_vl import generate_text, generate_text_batch  # noqa: E402


class FakeImageProcessor:
    """The attributes of transformers' Qwen2VLImageProcessorFast that decide the size."""

    patch_size = 16
    merge_size = 2
    min_pixels = 50176
    max_pixels = 1003520


class FakeProcessor:
    def __init__(self) -> None:
        self.image_processor = FakeImageProcessor()


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


PROMPT = f"<|im_start|>user\n{HF_IMAGE_PLACEHOLDER}Extrai<|im_end|>\n<|im_start|>assistant\n"


class LlamaServerClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = LlamaServerModel("http://server:1/", props={"media_marker": "<__m__>", "model_path": "v20.gguf"})

    def test_image_size_follows_the_processor_rule(self) -> None:
        processor = FakeProcessor()
        # Sides rounded to multiples of 32 within the budget.
        self.assertEqual(processor_image_size(processor, Image.new("RGB", (300, 500)), 602112), (288, 512))
        # A 12 MP photo shrinks to the budget, keeping the aspect ratio.
        width, height = processor_image_size(processor, Image.new("RGB", (3024, 4032)), None)
        self.assertEqual((width, height), (864, 1152))
        self.assertLessEqual(width * height, 1003520)
        self.assertEqual(processor_image_size(processor, Image.new("RGB", (3024, 4032)), 602112), (672, 896))
        # A tiny image grows to min_pixels.
        self.assertEqual(processor_image_size(processor, Image.new("RGB", (30, 50)), None), (192, 320))

    def test_slots_come_from_the_server(self) -> None:
        self.assertEqual(self.model.slots, 1)
        parallel = LlamaServerModel("http://server:1", props={"media_marker": "<__m__>", "total_slots": 2})
        self.assertEqual(parallel.slots, 2)

    def test_request_replaces_the_image_placeholder_and_is_greedy(self) -> None:
        body = self.model.request_body(PROMPT, b"png", 256)
        prompt = body["prompt"]["prompt_string"]
        self.assertNotIn(HF_IMAGE_PLACEHOLDER, prompt)
        self.assertEqual(prompt.count("<__m__>"), 1)
        self.assertEqual(body["prompt"]["multimodal_data"], [base64.b64encode(b"png").decode()])
        self.assertEqual((body["top_k"], body["temperature"], body["n_predict"]), (1, 0, 256))
        with self.assertRaises(ValueError):
            self.model.request_body("no image", b"png", 10)

    def test_generate_text_routes_to_the_server_with_resized_image(self) -> None:
        sent = {}

        def fake_urlopen(request, timeout):
            sent["url"] = request.full_url
            sent["body"] = json.loads(request.data)
            return FakeResponse({"content": '{"total":"1,00"}', "timings": {"predicted_n": 5}})

        with patch("llama_server_client.urllib.request.urlopen", fake_urlopen):
            raw = generate_text(self.model, FakeProcessor(), PROMPT, Image.new("RGB", (300, 500)), 64)
            batch = generate_text_batch(
                self.model, FakeProcessor(), PROMPT, [Image.new("RGB", (30, 50))] * 2, 64
            )
        self.assertEqual(raw, '{"total":"1,00"}')
        self.assertEqual(batch, ['{"total":"1,00"}'] * 2)
        self.assertEqual(sent["url"], "http://server:1/completion")
        png = base64.b64decode(sent["body"]["prompt"]["multimodal_data"][0])
        self.assertEqual(Image.open(io.BytesIO(png)).size, (192, 320))
        self.assertEqual(self.model.last_timings["image_size"], [192, 320])

    def test_pixel_budget_is_an_argument(self) -> None:
        sent = {}

        def fake_urlopen(request, timeout):
            sent["body"] = json.loads(request.data)
            return FakeResponse({"content": "{}"})

        processor = FakeProcessor()
        with patch("llama_server_client.urllib.request.urlopen", fake_urlopen):
            generate_text(self.model, processor, PROMPT, Image.new("RGB", (3024, 4032)), 64, 602112)
        png = base64.b64decode(sent["body"]["prompt"]["multimodal_data"][0])
        self.assertEqual(Image.open(io.BytesIO(png)).size, (672, 896))
        self.assertEqual(processor.image_processor.max_pixels, 1003520)  # untouched

    def test_completion_reports_the_token_limit(self) -> None:
        def fake_urlopen(request, timeout):
            return FakeResponse({"content": '{"items":[', "stop_type": "limit", "tokens_predicted": 64})

        with patch("llama_server_client.urllib.request.urlopen", fake_urlopen):
            raw = generate_text(self.model, FakeProcessor(), PROMPT, Image.new("RGB", (30, 50)), 64)
        self.assertEqual(raw, '{"items":[')
        self.assertTrue(hit_token_limit(raw))
        self.assertEqual(raw.tokens_predicted, 64)
        self.assertFalse(hit_token_limit(Completion.from_response({"content": "{}", "stop_type": "eos"})))
        self.assertFalse(hit_token_limit("plain text"))


class BusySlotsTests(unittest.TestCase):
    def busy(self, payload):
        with patch("llama_server_client.urllib.request.urlopen", lambda request, timeout: FakeResponse(payload)):
            return llama_server_busy("http://server:1")

    def test_reads_the_slots(self) -> None:
        self.assertTrue(self.busy([{"id": 0, "is_processing": False}, {"id": 1, "is_processing": True}]))
        self.assertFalse(self.busy([{"id": 0, "is_processing": False}, {"id": 1, "is_processing": False}]))
        self.assertTrue(self.busy([{"id": 0, "state": 1}]))   # older llama.cpp builds
        self.assertFalse(self.busy([{"id": 0, "state": 0}]))
        self.assertIsNone(self.busy({"error": "slots endpoint disabled"}))
        self.assertIsNone(llama_server_busy("http://127.0.0.1:1", timeout=0.2))  # nothing there


class SlotLimitTests(unittest.TestCase):
    def test_no_more_completions_at_once_than_the_server_has_slots(self) -> None:
        state = {"running": 0, "peak": 0}
        lock = threading.Lock()

        def slow_urlopen(request, timeout):
            with lock:
                state["running"] += 1
                state["peak"] = max(state["peak"], state["running"])
            time.sleep(0.05)
            with lock:
                state["running"] -= 1
            return FakeResponse({"content": "{}"})

        # Two models of the same server (a model switch makes a new one) share its slots.
        props = {"media_marker": "<m>", "total_slots": 2}
        models = [LlamaServerModel("http://slots-test:1", props=props) for _ in range(2)]
        with patch("llama_server_client.urllib.request.urlopen", slow_urlopen):
            with ThreadPoolExecutor(max_workers=8) as pool:
                answers = list(pool.map(lambda i: models[i % 2].generate_text_only("p", 8), range(8)))
        self.assertEqual(answers, ["{}"] * 8)
        self.assertEqual(state["peak"], 2)

    def test_a_cancelled_reading_sends_nothing(self) -> None:
        model = LlamaServerModel("http://cancel-test:1", props={"media_marker": "<m>", "total_slots": 1})
        cancel = threading.Event()
        cancel.set()
        with patch("llama_server_client.urllib.request.urlopen") as urlopen:
            with self.assertRaises(ReadingCancelled):
                model.generate_text_only("p", 8, cancel=cancel)
            urlopen.assert_not_called()

    def test_cancel_while_waiting_for_a_slot(self) -> None:
        model = LlamaServerModel("http://wait-test:1", props={"media_marker": "<m>", "total_slots": 1})
        cancel = threading.Event()
        model._slots_free.acquire()  # another reading holds the only slot
        try:
            threading.Timer(0.3, cancel.set).start()
            started = time.perf_counter()
            with patch("llama_server_client.urllib.request.urlopen") as urlopen:
                with self.assertRaises(ReadingCancelled):
                    model.generate_text_only("p", 8, cancel=cancel)
                urlopen.assert_not_called()
            self.assertLess(time.perf_counter() - started, 2)
        finally:
            model._slots_free.release()


class EncodedImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = LlamaServerModel("http://server:1", props={"media_marker": "<m>"})

    def test_an_image_is_encoded_once_per_size(self) -> None:
        image = Image.new("RGB", (300, 500), "white")
        with patch.object(Image.Image, "save", autospec=True, side_effect=Image.Image.save) as save:
            first = self.model.encoded_image(image, (288, 512))
            again = self.model.encoded_image(image, (288, 512))
            self.assertEqual(save.call_count, 1)
            self.model.encoded_image(image, (96, 160))
            self.assertEqual(save.call_count, 2)
            # Same pixels, another object: encoded on its own.
            self.model.encoded_image(image.copy(), (288, 512))
            self.assertEqual(save.call_count, 3)
        self.assertIs(first, again)
        self.assertEqual(Image.open(io.BytesIO(first)).size, (288, 512))

    def test_concurrent_requests_share_one_encoding(self) -> None:
        image = Image.new("RGB", (600, 900), "white")
        with patch.object(Image.Image, "save", autospec=True, side_effect=Image.Image.save) as save:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: self.model.encoded_image(image, (576, 896)), range(8)))
        self.assertEqual(save.call_count, 1)
        self.assertEqual(len(set(results)), 1)

    def test_the_cache_is_bounded(self) -> None:
        kept = [Image.new("RGB", (40, 40)) for _ in range(3 * LlamaServerModel.ENCODED_IMAGES)]
        for image in kept:
            self.model.encoded_image(image, (32, 32))
        self.assertLessEqual(len(self.model._encoded), LlamaServerModel.ENCODED_IMAGES)


class ConcurrentCropTests(unittest.TestCase):
    def test_crops_run_at_once_and_keep_their_order(self) -> None:
        state = {"running": 0, "peak": 0}
        lock = threading.Lock()

        class SlowModel(LlamaServerModel):
            def generate(self, processor, prompt, image, max_new_tokens, **kwargs):
                with lock:
                    state["running"] += 1
                    state["peak"] = max(state["peak"], state["running"])
                time.sleep(0.05 * (10 - image.width))  # later crops finish first
                with lock:
                    state["running"] -= 1
                return str(image.width)

        model = SlowModel("http://server:1", props={"media_marker": "<m>", "total_slots": 4})
        images = [Image.new("RGB", (width, 5)) for width in range(1, 7)]
        self.assertEqual(generate_text_batch(model, FakeProcessor(), PROMPT, images, 8),
                         [str(width) for width in range(1, 7)])
        self.assertEqual(state["peak"], 4)


if __name__ == "__main__":
    unittest.main()
