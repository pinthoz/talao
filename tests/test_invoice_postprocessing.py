from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_company import CompanyLexicon  # noqa: E402
from invoice_postprocessing import (  # noqa: E402
    load_company_registry,
    postprocess_prediction,
    save_company_mapping,
    unique_registry_nif_correction,
)


class PostprocessingTests(unittest.TestCase):
    def test_consumer_final_text_is_empty_buyer_without_number(self) -> None:
        prediction, audit = postprocess_prediction(
            {"company": "farmacia", "nif_seller": "502776307",
             "nif_buyer": "NIF: Consumidor Final"}
        )
        self.assertEqual(prediction["nif_buyer"], "")
        self.assertEqual(audit["changes"]["nif_buyer"]["reason"],
                         "consumer_final_without_number")

    def test_explicit_buyer_nif_is_not_cleared(self) -> None:
        prediction, _ = postprocess_prediction(
            {"company": "farmacia", "nif_seller": "502776307",
             "nif_buyer": "187577315"}
        )
        self.assertEqual(prediction["nif_buyer"], "187577315")

    def test_consumer_final_text_with_digits_is_not_silently_cleared(self) -> None:
        prediction, _ = postprocess_prediction(
            {"company": "x", "nif_seller": "502776307",
             "nif_buyer": "Consumidor Final 187577315"}
        )
        self.assertNotEqual(prediction["nif_buyer"], "")

    def test_normalizes_valid_nifs_and_canonicalizes_company(self) -> None:
        prediction, audit = postprocess_prediction(
            {
                "company": "new hamburgology",
                "nif_seller": "PT 506 784 363",
                "nif_buyer": "510 776 914",
            },
            {"506784363": "h3 new hamburgology"},
        )
        self.assertEqual(prediction["nif_seller"], "506784363")
        self.assertEqual(prediction["nif_buyer"], "510776914")
        self.assertEqual(prediction["company"], "h3 new hamburgology")
        self.assertTrue(audit["applied"])

    def test_corrects_unique_one_digit_seller_from_verified_registry(self) -> None:
        prediction, audit = postprocess_prediction(
            {"company": "x", "nif_seller": "506784361", "nif_buyer": ""},
            {"506784363": "h3 new hamburgology"},
        )
        self.assertEqual(prediction["nif_seller"], "506784363")
        self.assertEqual(prediction["company"], "h3 new hamburgology")
        self.assertEqual(
            audit["changes"]["nif_seller"]["reason"],
            "unique_registry_hamming_1",
        )

    def test_preserves_invalid_seller_without_registry_match(self) -> None:
        prediction, audit = postprocess_prediction(
            {"company": "x", "nif_seller": "506784361", "nif_buyer": ""},
            {"502011475": "continente"},
        )
        self.assertEqual(prediction["nif_seller"], "506784361")
        self.assertFalse(audit["applied"])

    def test_registry_nif_correction_rejects_valid_and_non_nine_digit_values(self) -> None:
        registry = {"506784363": "h3 new hamburgology"}
        self.assertIsNone(unique_registry_nif_correction("506784363", registry))
        self.assertIsNone(unique_registry_nif_correction("123", registry))

    def test_loads_and_validates_registry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "companies.json"
            path.write_text(
                json.dumps({"506784363": "h3 new hamburgology"}), encoding="utf-8"
            )
            self.assertEqual(
                load_company_registry(path), {"506784363": "h3 new hamburgology"}
            )

    def test_canonicalizes_company_from_training_lexicon(self) -> None:
        prediction, audit = postprocess_prediction(
            {"company": "new hamburgology", "nif_seller": "", "nif_buyer": ""},
            company_lexicon=CompanyLexicon(
                companies=("h3 new hamburgology",), aliases={}
            ),
        )
        self.assertEqual(prediction["company"], "h3 new hamburgology")
        self.assertEqual(audit["changes"]["company"]["reason"], "canonical_contains_prediction")

    def test_applies_the_canonical_company_format(self) -> None:
        prediction, audit = postprocess_prediction(
            {"company": "Carvalho, Batista, Lda.", "nif_seller": "", "nif_buyer": ""}
        )
        self.assertEqual(prediction["company"], "carvalho, batista, lda")
        self.assertEqual(audit["changes"]["company"]["reason"], "canonical_format")
        prediction, audit = postprocess_prediction(
            {"company": "x", "nif_seller": "506784363", "nif_buyer": ""},
            {"506784363": "H3 New Hamburgology, S.A."},
        )
        self.assertEqual(prediction["company"], "h3 new hamburgology, sa")
        self.assertEqual(audit["changes"]["company"], {
            "from": "x", "to": "h3 new hamburgology, sa", "reason": "seller_nif:506784363+format",
        })

    def test_saves_verified_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "companies.json"
            registry = save_company_mapping(
                "PT 506 784 363", "h3 new hamburgology", path
            )
            self.assertEqual(registry, {"506784363": "h3 new hamburgology"})
            self.assertEqual(load_company_registry(path), registry)

    def test_canonicalizes_continente_from_verified_seller_nif(self) -> None:
        prediction, audit = postprocess_prediction(
            {
                "company": "modelo continente supermercados s.a.",
                "nif_seller": "502011475",
                "nif_buyer": "",
            },
            {"502011475": "continente"},
        )
        self.assertEqual(prediction["company"], "continente")
        self.assertEqual(
            audit["changes"]["company"]["reason"], "seller_nif:502011475"
        )


if __name__ == "__main__":
    unittest.main()
