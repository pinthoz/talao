from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import torch  # noqa: E402

from predict_qwen3_vl import (  # noqa: E402
    load_completed_prediction_ids,
    recover_seller_header_once,
    temporary_processor_max_pixels,
    use_linear_patch_embedding,
    visual_resolution_kwargs,
)


class FakeVisionPatchEmbed(torch.nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.proj = torch.nn.Conv3d(3, 8, kernel_size=(2, 4, 4), stride=(2, 4, 4), bias=True)

    def forward(self, hidden_states: torch.Tensor) -> torch.Tensor:
        hidden_states = hidden_states.view(-1, 3, 2, 4, 4)
        return self.proj(hidden_states).view(-1, 8)


class VisualRuntimeTests(unittest.TestCase):
    def test_linear_patch_embedding_matches_conv3d(self) -> None:
        torch.manual_seed(0)
        model = torch.nn.Sequential(FakeVisionPatchEmbed())
        patches = torch.randn(5, 3 * 2 * 4 * 4)
        expected = model(patches)
        self.assertEqual(use_linear_patch_embedding(model), 1)
        torch.testing.assert_close(model(patches), expected, rtol=1e-5, atol=1e-5)

    def test_passes_the_active_pixel_budget_per_call(self) -> None:
        class ImageProcessor:
            max_pixels = 1003520

        class Processor:
            image_processor = ImageProcessor()

        processor = Processor()
        with temporary_processor_max_pixels(processor, 602112):
            self.assertEqual(visual_resolution_kwargs(processor), {"max_pixels": 602112})
        self.assertEqual(visual_resolution_kwargs(processor), {"max_pixels": 1003520})
        self.assertEqual(visual_resolution_kwargs(object()), {})


class PredictionResumeTests(unittest.TestCase):
    def test_temporarily_changes_and_restores_visual_resolution(self) -> None:
        class ImageProcessor:
            max_pixels = 1003520

        class Processor:
            image_processor = ImageProcessor()

        processor = Processor()
        with temporary_processor_max_pixels(processor, 602112):
            self.assertEqual(processor.image_processor.max_pixels, 602112)
        self.assertEqual(processor.image_processor.max_pixels, 1003520)

    def test_loads_completed_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.jsonl"
            path.write_text(
                json.dumps({"sample_id": "one", "prediction": {}}) + "\n"
                + json.dumps({"sample_id": "two", "prediction": {}}) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(load_completed_prediction_ids(path), {"one", "two"})

    def test_fast_seller_header_uses_one_tight_crop(self) -> None:
        class Processor:
            @staticmethod
            def apply_chat_template(*args, **kwargs):
                return "prompt"

        image = Image.new("RGB", (100, 200), "white")
        with patch(
            "predict_qwen3_vl.generate_text",
            return_value='{"company":"h3 new hamburgology","nif_seller":"506784363"}',
        ) as generate:
            result = recover_seller_header_once(
                object(), Processor(), image, max_new_tokens=64, crop_ratio=0.45
            )
        self.assertEqual(result["selected"]["nif_seller"], "506784363")
        self.assertEqual(result["selected"]["company"], "h3 new hamburgology")
        self.assertEqual(result["crop_size"], [100, 90])
        self.assertEqual(generate.call_count, 1)

    def test_rejects_partial_last_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.jsonl"
            path.write_text('{"sample_id":"one"', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_completed_prediction_ids(path)

    def test_rejects_duplicate_ids(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "predictions.jsonl"
            line = json.dumps({"sample_id": "one", "prediction": {}})
            path.write_text(line + "\n" + line + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_completed_prediction_ids(path)


if __name__ == "__main__":
    unittest.main()
