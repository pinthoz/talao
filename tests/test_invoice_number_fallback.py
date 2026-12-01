from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_number_fallback import (  # noqa: E402
    InvoiceNumberCandidate,
    invoice_number_crops,
    invoice_number_invalid_reason,
    normalize_invoice_number,
    parse_invoice_number_output,
    select_invoice_number_candidate,
)


class InvoiceNumberFallbackTests(unittest.TestCase):
    def test_accepts_realistic_document_numbers(self) -> None:
        for value in ("FTN 2026/1956", "FT 129/9924", "(VC) 41396", "679 - 17"):
            with self.subTest(value=value):
                self.assertEqual(normalize_invoice_number(value), value)

    def test_rejects_other_invoice_fields(self) -> None:
        for value in ("", "ATCUD J62BJPTM-1956", "515687316", "80,50", "2026-09-25"):
            with self.subTest(value=value):
                self.assertIsNone(normalize_invoice_number(value))

    def test_reports_empty_and_invalid_values(self) -> None:
        self.assertEqual(invoice_number_invalid_reason(""), "empty")
        self.assertEqual(invoice_number_invalid_reason("ATCUD 123"), "invalid_format")
        self.assertIsNone(invoice_number_invalid_reason("FT 129/9924"))

    def test_parses_and_selects_two_matching_crops(self) -> None:
        raw = '{"invoice_number":"FT 129/9924"}'
        self.assertEqual(parse_invoice_number_output(raw), "FT 129/9924")
        candidates = [
            InvoiceNumberCandidate("header", raw, "FT 129/9924", "FT 129/9924"),
            InvoiceNumberCandidate("upper", raw, "ft 129/9924", "ft 129/9924"),
        ]
        self.assertEqual(
            select_invoice_number_candidate(candidates), ("FT 129/9924", 2)
        )

    def test_crops_focus_on_the_upper_document(self) -> None:
        crops = invoice_number_crops(Image.new("RGB", (1000, 2000)))
        self.assertEqual(set(crops), {"header", "upper", "middle"})
        self.assertEqual(crops["header"].size, (1000, 900))
        self.assertEqual(crops["upper"].size, (1000, 1200))


if __name__ == "__main__":
    unittest.main()
