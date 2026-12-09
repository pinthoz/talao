"""The invoice date as YYYY-MM-DD, and text that is no date left as it came."""
from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_dates import is_valid_date, normalize_date  # noqa: E402
from invoice_orientation import plausibility_score  # noqa: E402

TODAY = date(2026, 12, 9)


class NormalizeDateTests(unittest.TestCase):
    def test_printed_formats_become_iso(self) -> None:
        cases = {
            "2024-05-01": "2024-05-01",
            "2024/5/1": "2024-05-01",
            "01/05/2024": "2024-05-01",
            "1-5-2024": "2024-05-01",
            "01.05.24": "2024-05-01",
            "31/12/99": "31/12/99",          # 2099: not a receipt's year
            "01/05/2024 12:30": "2024-05-01",
            "2024-05-01T12:30:05": "2024-05-01",
            "1 mai 2024": "2024-05-01",
            "03-Nov-2025": "2025-11-03",
            "3 de dezembro de 2026": "2026-12-03",
            " 01 / 05 / 2024 ": "2024-05-01",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_date(raw, today=TODAY), expected)

    def test_text_that_is_no_plausible_date_is_left_alone(self) -> None:
        for raw in ("", "ontem", "31/02/2024", "2024-13-01", "05/23/2024", "1985-01-01", "01/01/2028",
                    "12:30", "2024", "FT 2024/123"):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_date(raw, today=TODAY), raw)
        self.assertEqual(normalize_date("01/01/2027", today=TODAY), "2027-01-01")  # next year is allowed
        self.assertEqual(normalize_date(None), "")

    def test_validity_and_the_orientation_score(self) -> None:
        self.assertTrue(is_valid_date("01.05.24"))
        self.assertFalse(is_valid_date("99.99.99"))
        self.assertEqual(plausibility_score({"date": "01/05/2024"}), 2)
        self.assertEqual(plausibility_score({"date": "2042-01-01"}), 0)


if __name__ == "__main__":
    unittest.main()
