import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_currency import normalize_currency
from invoice_postprocessing import postprocess_prediction
from invoice_company import CompanyLexicon
from qwen_invoice_utils import parse_json_output, prompt_messages


class InvoiceCurrencyTests(unittest.TestCase):
    def test_common_symbols_and_codes(self) -> None:
        self.assertEqual(normalize_currency("", amount_text="£45.20"), "GBP")
        self.assertEqual(normalize_currency("€"), "EUR")
        self.assertEqual(normalize_currency("US$"), "USD")
        self.assertEqual(normalize_currency("CAD"), "CAD")
        self.assertEqual(normalize_currency("", amount_text="A$12.00"), "AUD")

    def test_ambiguous_symbols_are_not_guessed(self) -> None:
        self.assertEqual(normalize_currency("", amount_text="$20.00"), "")
        self.assertEqual(normalize_currency("$"), "")
        self.assertEqual(normalize_currency("", amount_text="¥200"), "")

    def test_v4_keeps_currency_without_changing_legacy_schema(self) -> None:
        raw = '{"company":"Five Guys","total":"45,20","currency":"GBP"}'
        self.assertEqual(parse_json_output(raw, extra_fields=("currency",))["currency"], "GBP")
        self.assertNotIn("currency", parse_json_output(raw))
        self.assertEqual(parse_json_output("bad", extra_fields=("currency",))["currency"], "")

    def test_v4_prompt_is_international(self) -> None:
        messages = prompt_messages("v4", include_iva_rows=True)
        system_text = messages[0]["content"][0]["text"]
        user_text = messages[1]["content"][1]["text"]
        self.assertIn("any language or country", system_text)
        self.assertIn("currency", user_text)
        self.assertIn("iva_rows", user_text)

    def test_international_postprocessing_preserves_foreign_tax_id(self) -> None:
        result, _ = postprocess_prediction(
            {"company": "Example", "nif_seller": "GB 502604794", "currency": "GBP"},
            company_registry={},
            company_lexicon=CompanyLexicon(companies=(), aliases={}),
            normalize_pt_nifs=False,
        )
        self.assertEqual(result["nif_seller"], "GB 502604794")


if __name__ == "__main__":
    unittest.main()
