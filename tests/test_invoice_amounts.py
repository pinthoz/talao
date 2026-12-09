"""The one money parser: Portuguese and English separators, signs, currency."""
from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_amounts import format_amount, parse_amount  # noqa: E402
from invoice_items import items_total_check, parse_items_output  # noqa: E402
from invoice_orientation import plausibility_score  # noqa: E402


class ParseAmountTests(unittest.TestCase):
    def test_portuguese_and_english_separators(self) -> None:
        cases = {
            "1.234,56": Decimal("1234.56"),
            "1,234.56": Decimal("1234.56"),
            "1 234,56": Decimal("1234.56"),
            "1.234.567,8": Decimal("1234567.8"),
            "1,234,567": Decimal("1234567"),
            "12,30": Decimal("12.30"),
            "12.30": Decimal("12.30"),
            "15": Decimal("15"),
            "12,": Decimal("12"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw), expected)

    def test_signs_currency_and_tax_letters(self) -> None:
        cases = {
            "2,00-": Decimal("-2.00"),
            "-2,00": Decimal("-2.00"),
            "−2,00": Decimal("-2.00"),
            "(5,00)": Decimal("-5.00"),
            "+3,10": Decimal("3.10"),
            "12,30 €": Decimal("12.30"),
            "EUR 12.30": Decimal("12.30"),
            "€ 1.234,56": Decimal("1234.56"),
            "1,29 A": Decimal("1.29"),
            "1,29 (B)": Decimal("1.29"),
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_amount(raw), expected)

    def test_not_amounts(self) -> None:
        for raw in ("", None, "total", "1,23,45", "1.2.3", "12,30 kg", "1,234.5.6", ",50", "13%", "--2"):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_amount(raw))

    def test_three_digits_after_one_separator(self) -> None:
        self.assertEqual(parse_amount("0,278"), Decimal("0.278"))
        self.assertEqual(parse_amount("1.234", three_decimals="thousands"), Decimal("1234"))
        self.assertIsNone(parse_amount("75.000", three_decimals="reject"))
        # Two kinds of separator are never ambiguous.
        self.assertEqual(parse_amount("1.234,567", three_decimals="reject"), Decimal("1234.567"))
        with self.assertRaises(ValueError):
            parse_amount("1", three_decimals="maybe")

    def test_format(self) -> None:
        self.assertEqual(format_amount(Decimal("1234.5")), "1234,50")
        self.assertEqual(format_amount(Decimal("-2")), "-2,00")
        self.assertEqual(format_amount(None), "")


class SharedParserUsersTests(unittest.TestCase):
    def test_items_read_english_thousands_and_trailing_minus(self) -> None:
        items = parse_items_output(
            '{"items":[{"descricao":"TV","valor":"1,234.56"},{"descricao":"Vale","valor":"2,00-"}]}'
        )
        self.assertEqual([item["amount"] for item in items], ["1234,56", "-2,00"])
        self.assertTrue(items_total_check(items, "1.232,56")["matches_total"])

    def test_orientation_score_reads_english_totals(self) -> None:
        self.assertEqual(plausibility_score({"total": "1,234.56"}), 2)
        self.assertEqual(plausibility_score({"total": "-5,00"}), 0)


if __name__ == "__main__":
    unittest.main()
