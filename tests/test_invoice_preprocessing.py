from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_preprocessing import focus_receipt, prepare_invoice_image  # noqa: E402


class InvoicePreprocessingTests(unittest.TestCase):
    def test_crops_clear_central_receipt_without_cutting_height(self) -> None:
        image = Image.new("RGB", (1000, 1400), (45, 38, 32))
        draw = ImageDraw.Draw(image)
        draw.rectangle((280, 0, 760, 1399), fill=(236, 232, 210))
        for y in range(80, 1300, 55):
            draw.rectangle((320, y, 710, y + 7), fill=(35, 35, 30))

        focused, audit = focus_receipt(image)

        self.assertTrue(audit["applied"])
        self.assertEqual(focused.height, image.height)
        self.assertLess(focused.width, 600)
        left, top, right, bottom = audit["bounds"]
        self.assertLessEqual(left, 280)
        self.assertGreaterEqual(right, 760)
        self.assertEqual((top, bottom), (0, image.height))

    def test_keeps_ambiguous_full_frame_paper(self) -> None:
        image = Image.new("RGB", (600, 900), (240, 240, 235))

        focused, audit = focus_receipt(image)

        self.assertFalse(audit["applied"])
        self.assertEqual(focused.size, image.size)
        self.assertEqual(audit["reason"], "crop_would_be_negligible")

    def test_none_mode_is_identity_in_dimensions(self) -> None:
        image = Image.new("RGB", (400, 700), "white")

        prepared, audit = prepare_invoice_image(image, "none")

        self.assertEqual(prepared.size, image.size)
        self.assertFalse(audit["applied"])
        self.assertEqual(audit["reason"], "disabled")

    def test_rejects_unknown_mode(self) -> None:
        with self.assertRaisesRegex(ValueError, "image focus desconhecido"):
            prepare_invoice_image(Image.new("RGB", (400, 700)), "zoom")


if __name__ == "__main__":
    unittest.main()
