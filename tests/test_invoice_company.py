from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_company import (  # noqa: E402
    CompanyCandidate,
    CompanyLexicon,
    canonicalize_company,
    company_fallback_reasons,
    load_deployment_company_lexicon,
    normalize_company_text,
    select_company_candidate,
)


class CompanyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.lexicon = CompanyLexicon(
            companies=(
                "h3 new hamburgology",
                "bricomarché",
                "intermarché malveira",
                "propel produtos de petróleo, lda.",
            ),
            aliases={},
        )

    def test_normalizes_accents_and_punctuation(self) -> None:
        self.assertEqual(normalize_company_text("Bricomarché, LDA."), "bricomarche lda")

    def test_maps_unique_short_form(self) -> None:
        match = canonicalize_company("new hamburgology", self.lexicon)
        self.assertEqual(match.canonical, "h3 new hamburgology")

    def test_maps_ocr_near_match(self) -> None:
        match = canonicalize_company("brico marche", self.lexicon)
        self.assertEqual(match.canonical, "bricomarché")

    def test_does_not_guess_unknown_company(self) -> None:
        match = canonicalize_company("empresa completamente nova", self.lexicon)
        self.assertFalse(match.matched)
        self.assertIn("not_in_training_lexicon", company_fallback_reasons(match.original, match))

    def test_conservative_fallback_accepts_plausible_unknown_company(self) -> None:
        match = canonicalize_company("empresa completamente nova", self.lexicon)
        self.assertEqual(
            company_fallback_reasons(match.original, match, policy="conservative"), []
        )

    def test_conservative_fallback_rejects_empty_or_numeric_value(self) -> None:
        empty = canonicalize_company("", self.lexicon)
        numeric = canonicalize_company("4500-205", self.lexicon)
        self.assertEqual(
            company_fallback_reasons("", empty, policy="conservative"),
            ["empty_company"],
        )
        self.assertIn(
            "looks_like_address_or_number",
            company_fallback_reasons("4500-205", numeric, policy="conservative"),
        )

    def test_requires_consensus_for_visual_fallback(self) -> None:
        candidates = [
            CompanyCandidate("full", "Bricomarche", "{}", "bricomarché", 0.95, "fuzzy"),
            CompanyCandidate("header", "bricomarché", "{}", "bricomarché", 1.0, "exact"),
            CompanyCandidate("upper", "outra", "{}", "", 0.0, "unresolved"),
        ]
        selected, agreement = select_company_candidate(candidates, min_agreement=2)
        self.assertEqual(selected, "bricomarché")
        self.assertEqual(agreement, 2)

    def test_one_word_names_match_only_at_the_start(self) -> None:
        lexicon = CompanyLexicon(companies=("amelia", "aki", "eva", "galp", "worten"), aliases={})
        for name in ("Farmácia Amélia", "Talho Aki", "Pastelaria Eva", "Posto da Galp"):
            with self.subTest(name=name):
                self.assertFalse(canonicalize_company(name, lexicon).matched)
        for name, canonical in (("Galp Energia", "galp"), ("WORTEN Equipamentos para o Lar SA", "worten"),
                                ("Amélia", "amelia"), ("aki", "aki")):
            with self.subTest(name=name):
                self.assertEqual(canonicalize_company(name, lexicon).canonical, canonical)

    def test_one_word_entries_of_the_real_lexicon(self) -> None:
        lexicon = load_deployment_company_lexicon()
        self.assertFalse(canonicalize_company("Farmácia Amélia", lexicon).matched)
        self.assertEqual(canonicalize_company("Intermarché Lamego", lexicon).canonical, "intermarche")

    def test_deployment_aliases_are_explicit_and_separate(self) -> None:
        lexicon = load_deployment_company_lexicon()
        self.assertEqual(
            canonicalize_company("new hamburgology", lexicon).canonical,
            "h3 new hamburgology",
        )
        self.assertEqual(
            canonicalize_company(
                "Modelo Continente Hipermercados, S.A.", lexicon
            ).canonical,
            "continente",
        )


if __name__ == "__main__":
    unittest.main()
