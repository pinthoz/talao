from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_total_fallback import (  # noqa: E402
    TotalCandidate,
    normalize_total,
    select_total_candidate,
    total_crops,
    total_invalid_reason,
)


class NormalizeTotalTests(unittest.TestCase):
    def test_normalizes_portuguese_and_international_amounts(self) -> None:
        cases = {
            "1,35 €": "1,35",
            "EUR 1.35": "1,35",
            "1.234,56": "1234,56",
            "1,234.56": "1234,56",
            "001,5": "1,50",
            "20": "20,00",
            "15": "15,00",
            "1.234": None,
            "12,30-": "-12,30",
            "-1,35": "-1,35",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_total(raw), expected)

    def test_rejects_empty_invalid_ambiguous_and_zero_values(self) -> None:
        # Credit notes keep their sign; zero is not a total.
        for raw in ("", "total", "75.000", "1,23,45", "0", "0,00"):
            with self.subTest(raw=raw):
                self.assertIsNone(normalize_total(raw))

    def test_reports_trigger_reason(self) -> None:
        self.assertEqual(total_invalid_reason(""), "empty")
        self.assertEqual(total_invalid_reason("75.000"), "invalid_format")
        self.assertIsNone(total_invalid_reason("1,35"))


class CandidateSelectionTests(unittest.TestCase):
    def candidate(self, crop: str, normalized: str | None) -> TotalCandidate:
        return TotalCandidate(crop, "{}", normalized or "", normalized)

    def test_requires_consensus_by_default(self) -> None:
        candidates = [
            self.candidate("full", "1,35"),
            self.candidate("upper", None),
            self.candidate("middle", "1,35"),
        ]
        self.assertEqual(select_total_candidate(candidates), ("1,35", 2))

    def test_does_not_apply_single_unconfirmed_value(self) -> None:
        candidates = [
            self.candidate("full", "23,00"),
            self.candidate("upper", "12,00"),
        ]
        self.assertEqual(select_total_candidate(candidates), (None, 1))


class CropTests(unittest.TestCase):
    def test_returns_overlapping_named_regions(self) -> None:
        crops = total_crops(Image.new("RGB", (1000, 2000)))
        self.assertEqual([name for name, _ in crops], ["full", "upper", "middle", "lower"])
        self.assertEqual(crops[0][1].size, (1000, 2000))
        self.assertEqual(crops[2][1].size, (1000, 1000))
        self.assertEqual(crops[3][1].size, (1000, 1100))


if __name__ == "__main__":
    unittest.main()
