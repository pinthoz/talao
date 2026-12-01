from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from label_conventions import (  # noqa: E402
    apply_label_conventions,
    audit_labels,
    invoice_number_needs_review,
    item_id,
    normalize_company_format,
)


def row(sample_id, company, nif="502790024", invoice="FT A/1", split="train"):
    return {
        "sample_id": sample_id,
        "split": split,
        "image": f"{sample_id}.jpg",
        "label": {"company": company, "nif_seller": nif, "invoice_number": invoice},
    }


class CompanyFormatTests(unittest.TestCase):
    def test_canonical_format(self) -> None:
        cases = {
            "Infraestruturas de Portugal, S.A.": "infraestruturas de portugal, sa",
            "carvalho, batista, lda.": "carvalho, batista, lda",
            "autovidreira, l.da": "autovidreira, lda",
            "marinagel , similares de hotelaria,sa": "marinagel, similares de hotelaria, sa",
            "cp comboios de portugal, e. p. e.": "cp comboios de portugal, epe",
            "metropolitano de lisboa, e.p.e": "metropolitano de lisboa, epe",
            "  esil. parques  de estacionamento s.a.  ": "esil. parques de estacionamento sa",
            "pastelaria mourapão ii": "pastelaria mourapão ii",
            "brisa - concessão rodoviária s.a.": "brisa - concessão rodoviária sa",
            "": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_company_format(raw), expected)
                self.assertEqual(normalize_company_format(expected), expected)

    def test_does_not_touch_words_that_contain_legal_forms(self) -> None:
        self.assertEqual(normalize_company_format("vila da sabedoria"), "vila da sabedoria")
        self.assertEqual(normalize_company_format("casa lda bar"), "casa lda bar")


class AuditTests(unittest.TestCase):
    def test_trade_names_are_not_flagged(self) -> None:
        result = audit_labels([row("a", "ikea", nif="503115118"), row("b", "bp", nif="503115119")])
        self.assertEqual(result["review"], [])

    def test_format_only_differences_are_fixed_not_reviewed(self) -> None:
        result = audit_labels([row("a", "M Bricolage S.A."), row("b", "m bricolage sa")])
        self.assertEqual([fix["sample_id"] for fix in result["format_fixes"]], ["a"])
        self.assertEqual(result["review"], [])

    def test_every_image_of_a_seller_with_different_names_is_listed(self) -> None:
        rows = [row("a", "aki"), row("b", "m bricolage sa"), row("c", "aki")]
        review = audit_labels(rows)["review"]
        self.assertEqual(sorted(item["sample_id"] for item in review), ["a", "b", "c"])
        self.assertTrue(all(item["reason"] == "different_names_same_seller" for item in review))
        self.assertEqual(next(i for i in review if i["sample_id"] == "b")["other_labels"], ["aki"])

    def test_invoice_number_without_series_is_flagged(self) -> None:
        self.assertTrue(invoice_number_needs_review("679 - 17"))
        self.assertTrue(invoice_number_needs_review("077852"))
        self.assertFalse(invoice_number_needs_review("FT 2019A17/679"))
        self.assertFalse(invoice_number_needs_review(""))
        [item] = audit_labels([row("a", "x, lda", invoice="077852")])["review"]
        self.assertEqual((item["field"], item["current"]), ("invoice_number", "077852"))

    def test_item_id_changes_when_the_label_changes(self) -> None:
        self.assertEqual(item_id("a", "company", "x"), item_id("a", "company", "x"))
        self.assertNotEqual(item_id("a", "company", "x"), item_id("a", "company", "y"))


def decision(sample_id, field, current, to):
    return item_id(sample_id, field, current), {
        "sample_id": sample_id, "field": field, "from": current, "to": to,
        "decision": "keep" if to == current else "change",
    }


class ApplyConventionsTests(unittest.TestCase):
    def test_format_only(self) -> None:
        label, changes, used = apply_label_conventions(
            "a", {"company": "Repsol, S.A.", "invoice_number": "FT A/1", "total": "1,00"}, {}
        )
        self.assertEqual(label, {"company": "repsol, sa", "invoice_number": "FT A/1", "total": "1,00"})
        self.assertEqual(changes, [{"field": "company", "from": "Repsol, S.A.", "to": "repsol, sa", "reason": "format"}])
        self.assertEqual(used, [])

    def test_reviewed_values_are_applied_and_formatted(self) -> None:
        decisions = dict([
            # Keys use the formatted company, as in the review list.
            decision("a", "company", "repsol, sa", "Gespost"),
            decision("a", "invoice_number", "0086466", "  00806466 "),
        ])
        label, changes, used = apply_label_conventions(
            "a", {"company": "Repsol, S.A.", "invoice_number": "0086466"}, decisions
        )
        self.assertEqual((label["company"], label["invoice_number"]), ("gespost", "00806466"))
        self.assertEqual({c["reason"] for c in changes}, {"review"})
        self.assertEqual(sorted(used), sorted(decisions))

    def test_keep_decision_is_used_without_change(self) -> None:
        decisions = dict([decision("a", "invoice_number", "077852", "077852")])
        label, changes, used = apply_label_conventions("a", {"company": "x", "invoice_number": "077852"}, decisions)
        self.assertEqual((changes, used), ([], list(decisions)))

    def test_decision_for_a_changed_label_is_not_applied(self) -> None:
        decisions = dict([decision("a", "invoice_number", "077852", "FT A/077852")])
        label, _, used = apply_label_conventions("a", {"company": "x", "invoice_number": "077853"}, decisions)
        self.assertEqual((label["invoice_number"], used), ("077853", []))

    def test_mismatched_decision_raises(self) -> None:
        key, record = decision("a", "invoice_number", "077852", "1")
        with self.assertRaises(ValueError):
            apply_label_conventions("a", {"invoice_number": "077852"}, {key: {**record, "sample_id": "b"}})


if __name__ == "__main__":
    unittest.main()
