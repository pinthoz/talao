from __future__ import annotations

import sys
import unittest
from pathlib import Path

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_nif_fallback import (  # noqa: E402
    NifCandidate,
    consumer_final_agreement,
    is_consumer_final_buyer,
    is_consumer_final_evidence,
    nif_crops,
    nif_fallback_reasons,
    normalize_nif,
    parse_nif_output,
    reconstruct_nif_from_noisy_candidates,
    resolve_nif_value,
    select_nif_candidate,
    select_single_valid_candidate,
)


class NifValidationTests(unittest.TestCase):
    def test_normalizes_valid_portuguese_nifs(self) -> None:
        self.assertEqual(normalize_nif("PT 515 687 316"), "515687316")
        self.assertEqual(normalize_nif("502790024"), "502790024")

    def test_rejects_invalid_or_incomplete_nifs(self) -> None:
        for value in ("", "123", "515687317", "PT 000000001", "000000000"):
            with self.subTest(value=value):
                self.assertIsNone(normalize_nif(value))

    def test_first_digits_follow_the_tax_authority(self) -> None:
        def with_check_digit(eight: str) -> str:
            total = sum(int(digit) * weight for digit, weight in zip(eight, range(9, 1, -1)))
            check = 11 - total % 11
            return eight + str(0 if check >= 10 else check)

        for prefix in ("1", "2", "3", "5", "6", "8", "45", "70", "71", "72", "74", "75", "77", "78", "79",
                       "90", "91", "98", "99"):
            number = with_check_digit((prefix + "1234567")[:8])
            with self.subTest(valid=number):
                self.assertEqual(normalize_nif(number), number)
        for prefix in ("0", "4", "7", "40", "73", "76", "92", "97"):
            number = with_check_digit((prefix + "3123456")[:8])
            with self.subTest(invalid=number):
                self.assertIsNone(normalize_nif(number))
        self.assertIsNone(normalize_nif("012345679"))  # checksum-valid, no such first digit

    def test_generic_consumer_number_is_no_nif(self) -> None:
        self.assertIsNone(normalize_nif("999999990"))
        for value in ("999999990", "999 999 990", "Consumidor Final", "cons. final", "NIF: CONSUMIDOR FINAL"):
            with self.subTest(value=value):
                self.assertTrue(is_consumer_final_buyer(value))
                self.assertEqual(nif_fallback_reasons("515687316", value), [])
        self.assertFalse(is_consumer_final_buyer("Consumidor final 502790024"))
        self.assertFalse(is_consumer_final_buyer(""))
        self.assertFalse(is_consumer_final_buyer("502790024"))

    def test_detects_dual_missing_invalid_and_duplicate_cases(self) -> None:
        self.assertEqual(nif_fallback_reasons("515687316", ""), [])
        self.assertEqual(nif_fallback_reasons("515687316", "502790024"), [])
        self.assertIn("missing_seller", nif_fallback_reasons("", "502790024"))
        self.assertIn("possible_role_swap", nif_fallback_reasons("", "502790024"))
        self.assertIn("invalid_buyer", nif_fallback_reasons("515687316", "123"))
        self.assertIn("duplicate_nif", nif_fallback_reasons("515687316", "515687316"))


class NifParsingAndSelectionTests(unittest.TestCase):
    def candidate(self, crop: str, value: str | None) -> NifCandidate:
        return NifCandidate("seller", crop, "{}", value or "", value, "NIF")

    def test_single_valid_reading_wins_only_without_conflict(self) -> None:
        one = [self.candidate("header", "152455256"), self.candidate("upper", None)]
        self.assertEqual(select_single_valid_candidate(one), "152455256")
        repeated = one + [self.candidate("customer", "152455256")]
        self.assertEqual(select_single_valid_candidate(repeated), "152455256")
        conflict = one + [self.candidate("customer", "515687316")]
        self.assertIsNone(select_single_valid_candidate(conflict))
        # The other party's tax ID is never taken for this role.
        self.assertIsNone(select_single_valid_candidate(one, exclude="152455256"))
        self.assertEqual(select_single_valid_candidate(conflict, exclude="515687316"), "152455256")
        self.assertIsNone(select_single_valid_candidate([self.candidate("header", None)]))

    def test_parses_json_and_evidence(self) -> None:
        parsed = parse_nif_output(
            '```json\n{"nif_seller":"515687316","seller_evidence":"N. Contribuinte"}\n```'
        )
        self.assertEqual(parsed["nif_seller"], "515687316")
        self.assertEqual(parsed["seller_evidence"], "N. Contribuinte")

    def test_detects_consumer_final_only_from_explicit_buyer_evidence(self) -> None:
        self.assertTrue(is_consumer_final_evidence("NIF: Consumidor Final"))
        self.assertTrue(is_consumer_final_evidence("CONSUMIDOR FINAL"))
        self.assertFalse(is_consumer_final_evidence("NIF do cliente"))
        candidates = [
            NifCandidate("buyer", "header", "{}", "", None, "Consumidor Final"),
            NifCandidate("buyer", "upper", "{}", "", None, "NIF: consumidor final"),
            NifCandidate("buyer", "customer", "{}", "", None, ""),
        ]
        self.assertEqual(consumer_final_agreement(candidates), 2)

    def test_requires_two_matching_candidates(self) -> None:
        candidates = [
            self.candidate("full", "515687316"),
            self.candidate("header", "515687316"),
            self.candidate("upper", "502790024"),
        ]
        self.assertEqual(select_nif_candidate(candidates), ("515687316", 2))

    def test_recovers_nif_accidentally_written_in_evidence(self) -> None:
        self.assertEqual(resolve_nif_value("", "515687316"), ("515687316", "515687316"))
        self.assertEqual(resolve_nif_value("", "nome da empresa"), ("", None))

    def test_preserves_invalid_ocr_reading_from_evidence_for_consensus(self) -> None:
        self.assertEqual(resolve_nif_value("", "PT 516949458"), ("PT 516949458", None))

    def test_reconstructs_buyer_from_actual_crop_outputs(self) -> None:
        outputs = [
            ("full", "516949458", "FTN 2026/1956"),
            ("customer", "", "516946458"),
            ("buyer_detail", "", "PT 516949458"),
            ("lower", "", "PT516943458"),
        ]
        candidates = []
        for crop, value, evidence in outputs:
            resolved, normalized = resolve_nif_value(value, evidence)
            candidates.append(
                NifCandidate("buyer", crop, "{}", resolved, normalized, evidence)
            )
        self.assertEqual(
            reconstruct_nif_from_noisy_candidates(candidates),
            ("516948458", 4),
        )

    def test_context_crops_cover_header_and_customer_regions(self) -> None:
        crops = nif_crops(Image.new("RGB", (1000, 2000)))
        self.assertEqual(
            set(crops),
            {"full", "header", "upper", "customer", "buyer_detail", "lower"},
        )
        self.assertEqual(crops["header"].size, (1000, 900))
        self.assertEqual(crops["customer"].size, (1000, 900))
        self.assertEqual(crops["buyer_detail"].size, (1000, 560))

    def test_reconstructs_one_ambiguous_digit_using_checksum(self) -> None:
        candidates = [
            NifCandidate("buyer", "full", "{}", "516949458", None, ""),
            NifCandidate("buyer", "customer", "{}", "516946458", None, ""),
            NifCandidate("buyer", "lower", "{}", "516943458", None, ""),
        ]
        self.assertEqual(
            reconstruct_nif_from_noisy_candidates(candidates),
            ("516948458", 3),
        )

    def test_does_not_reconstruct_when_multiple_positions_are_uncertain(self) -> None:
        candidates = [
            NifCandidate("buyer", "full", "{}", "516949458", None, ""),
            NifCandidate("buyer", "customer", "{}", "516846458", None, ""),
        ]
        self.assertEqual(reconstruct_nif_from_noisy_candidates(candidates), (None, 0))

    def test_reconstructs_when_one_wrong_digit_has_a_weak_majority(self) -> None:
        candidates = [
            NifCandidate("buyer", "full", "{}", "516949458", None, ""),
            NifCandidate("buyer", "customer", "{}", "516946458", None, ""),
            NifCandidate("buyer", "detail", "{}", "516949458", None, ""),
            NifCandidate("buyer", "lower", "{}", "516943458", None, ""),
        ]
        self.assertEqual(
            reconstruct_nif_from_noisy_candidates(candidates),
            ("516948458", 4),
        )


if __name__ == "__main__":
    unittest.main()
