from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_augmentation import InvoiceAugmenter, PROFILES  # noqa: E402


class InvoiceAugmentationTests(unittest.TestCase):
    def test_ocr_safe_never_rotates_quarter_turns_and_preserves_size(self) -> None:
        profile = PROFILES["ocr_safe"]
        self.assertEqual(profile.orientation_probability, 0.0)
        self.assertGreater(profile.blur_probability, 0.0)
        self.assertGreater(profile.jpeg_probability, 0.0)

        image = Image.new("RGB", (120, 240), "white")
        augmented, operations = InvoiceAugmenter("ocr_safe", 1.0).augment(
            image, random.Random(4)
        )
        self.assertEqual(augmented.size, image.size)
        self.assertFalse(any(item.startswith("orientation=") for item in operations))


if __name__ == "__main__":
    unittest.main()
