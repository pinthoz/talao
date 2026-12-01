from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_company import CompanyLexicon
from invoice_confidence import (
    fallback_resolution,
    iva_fallback_reasons,
    nif_confidence_reasons,
)


class InvoiceConfidenceTests(unittest.TestCase):
    def test_detects_incomplete_iva_rows(self) -> None:
        self.assertEqual(
            iva_fallback_reasons("1,32", ("0,61",), policy="invalid"),
            ["probably_incomplete_iva_rows"],
        )
        self.assertEqual(
            iva_fallback_reasons("0,81", ("0,61", "0,52", "0,19")),
            [],
        )

    def test_strict_policy_requires_rows_for_nonempty_iva(self) -> None:
        self.assertEqual(iva_fallback_reasons("1,32", (), policy="invalid"), [])
        self.assertEqual(
            iva_fallback_reasons("1,32", (), policy="strict"),
            ["missing_iva_rows"],
        )
        self.assertEqual(iva_fallback_reasons("", (), policy="strict"), [])

    def test_detects_seller_company_conflict(self) -> None:
        lexicon = CompanyLexicon(companies=("continente", "otoshi"), aliases={})
        reasons = nif_confidence_reasons(
            "502011475",
            "",
            "otoshi",
            company_registry={"502011475": "continente"},
            company_lexicon=lexicon,
        )
        self.assertIn("seller_company_conflict", reasons)

    def test_adaptive_resolution_must_only_increase(self) -> None:
        self.assertTrue(fallback_resolution(602112, 1003520)["adaptive"])
        with self.assertRaises(ValueError):
            fallback_resolution(602112, 401408)


if __name__ == "__main__":
    unittest.main()
