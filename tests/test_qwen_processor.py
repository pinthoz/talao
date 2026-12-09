"""The torch-free processor: the same prompts and image sizes as transformers.

The comparison with transformers needs a model's processor folder
(models/v21/processor, or under TALAO_MODELS); without it only the
arithmetic and the template rendering are checked.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invoice_company import company_prompt_messages  # noqa: E402
from invoice_items import category_messages, items_messages  # noqa: E402
from invoice_iva_fallback import iva_prompt_messages  # noqa: E402
from invoice_nif_fallback import nif_prompt_messages  # noqa: E402
from qwen_invoice_utils import prompt_messages  # noqa: E402
from qwen_processor import ImageSizer, load_processor, smart_resize  # noqa: E402

PROCESSOR = Path(os.environ.get("TALAO_MODELS", ROOT / "models")) / "v21" / "processor"
TEMPLATE = (
    "{%- for message in messages %}<|im_start|>{{ message.role }}\n"
    "{%- for content in message.content %}{%- if content.type == 'image' %}<|vision_start|><|image_pad|><|vision_end|>"
    "{%- elif 'text' in content %}{{ content.text }}{%- endif %}{%- endfor %}<|im_end|>\n{% endfor %}"
    "{%- if add_generation_prompt %}<|im_start|>assistant\n{% endif %}"
)


def all_prompts() -> list[list[dict]]:
    prompts = [prompt_messages(version, include_iva_rows=rows)
               for version in ("legacy", "v2", "v3", "v4") for rows in (False, True)]
    return prompts + [items_messages(), category_messages(["PAO \"FORMA\"", "AÇÚCAR"], "Loja", ["Padaria", ""]),
                      nif_prompt_messages(), nif_prompt_messages("seller"), nif_prompt_messages("buyer"),
                      company_prompt_messages(), iva_prompt_messages()]


class SmartResizeTests(unittest.TestCase):
    def test_known_sizes(self) -> None:
        # (height, width) in, (height, width) out, factor 32 (patch 16 x merge 2).
        cases = {
            (500, 300, 602112): (512, 288),
            (4032, 3024, 1003520): (1152, 864),
            (4032, 3024, 602112): (896, 672),
            (50, 30, 1003520): (320, 192),
            (6000, 8000, 1003520): (864, 1152),
        }
        for (height, width, budget), expected in cases.items():
            with self.subTest(size=(height, width, budget)):
                resized = smart_resize(height, width, 32, 50176, budget)
                self.assertEqual(resized, expected)
                self.assertEqual(resized[0] % 32 + resized[1] % 32, 0)
                self.assertLessEqual(resized[0] * resized[1], budget)
        with self.assertRaises(ValueError):
            smart_resize(10, 3000, 32, 50176, 1003520)

    def test_sizer_takes_width_height(self) -> None:
        sizer = ImageSizer(patch_size=16, merge_size=2, min_pixels=50176, max_pixels=1003520)
        self.assertEqual(sizer.output_size((3024, 4032)), (864, 1152))
        self.assertEqual(sizer.output_size((3024, 4032), 602112), (672, 896))


class LoadProcessorTests(unittest.TestCase):
    def test_reads_the_folder_and_renders_like_a_chat_template(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "preprocessor_config.json").write_text(json.dumps(
                {"patch_size": 16, "merge_size": 2, "min_pixels": 50176, "max_pixels": 1003520}), encoding="utf-8")
            Path(folder, "chat_template.jinja").write_text(TEMPLATE, encoding="utf-8")
            Path(folder, "special_tokens_map.json").write_text(json.dumps(
                {"eos_token": {"content": "<|im_end|>"}}), encoding="utf-8")
            processor = load_processor(folder, max_pixels=602112)
        self.assertEqual(processor.image_processor.max_pixels, 602112)
        self.assertEqual(processor.image_processor.min_pixels, 50176)
        self.assertEqual(processor.special_tokens["eos_token"], "<|im_end|>")
        prompt = processor.apply_chat_template(items_messages(), tokenize=False, add_generation_prompt=True)
        self.assertEqual(prompt.count("<|image_pad|>"), 1)
        self.assertTrue(prompt.endswith("<|im_start|>assistant\n"))
        with self.assertRaises(ValueError):
            processor.apply_chat_template(items_messages(), tokenize=True)

    def test_importing_the_runtime_needs_no_torch(self) -> None:
        code = ("import sys; sys.path.insert(0, 'src'); import predict_qwen3_vl, qwen_processor; "
                "bad = [m for m in ('torch', 'transformers', 'peft', 'tqdm', 'torchvision') if m in sys.modules]; "
                "print(','.join(bad))")
        output = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(output.stdout.strip(), "")


@unittest.skipUnless((PROCESSOR / "preprocessor_config.json").is_file(), "no model processor on this computer")
@unittest.skipUnless(importlib.util.find_spec("transformers"), "transformers is not installed (optional)")
class SameAsTransformersTests(unittest.TestCase):
    """Byte-identical prompts and identical sizes to the Hugging Face processor."""

    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from transformers import AutoProcessor

        cls.hf = AutoProcessor.from_pretrained(PROCESSOR, min_pixels=50176, max_pixels=1003520)
        cls.light = load_processor(PROCESSOR, min_pixels=50176, max_pixels=1003520)

    def test_prompts(self) -> None:
        for messages in all_prompts():
            for generation in (True, False):
                self.assertEqual(
                    self.light.apply_chat_template(messages, tokenize=False, add_generation_prompt=generation),
                    self.hf.apply_chat_template(messages, tokenize=False, add_generation_prompt=generation),
                )

    def test_image_sizes(self) -> None:
        sizes = [(3024, 4032), (4032, 3024), (1200, 3000), (640, 480), (100, 200), (180, 4000), (6000, 8000),
                 (50, 60), (224, 224), (1001, 2999), (2047, 513)]
        for size in sizes:
            for budget in (None, 602112, 200000):
                with self.subTest(size=size, budget=budget):
                    kwargs = {"max_pixels": budget} if budget else {}
                    grid = self.hf.image_processor(images=[Image.new("RGB", size)], return_tensors="pt", **kwargs)
                    _, grid_height, grid_width = (int(value) for value in grid["image_grid_thw"][0])
                    self.assertEqual(self.light.image_processor.output_size(size, budget),
                                     (grid_width * 16, grid_height * 16))


if __name__ == "__main__":
    unittest.main()
