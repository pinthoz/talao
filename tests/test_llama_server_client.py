from __future__ import annotations

import base64
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llama_server_client import (  # noqa: E402
    HF_IMAGE_PLACEHOLDER,
    LlamaServerModel,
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


if __name__ == "__main__":
    unittest.main()
