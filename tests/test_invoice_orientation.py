from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_orientation import plausibility_score  # noqa: E402


GOOD = {
    "company": "Continente", "date": "2026-04-17", "address": "Rua A",
    "total": "51,24", "invoice_number": "FS 1/2", "nif_buyer": "",
    "iva_amount": "9,58", "nif_seller": "502011475",
}
GARBAGE = {"company": "", "date": "2026-19-77", "address": "", "total": "",
           "invoice_number": "", "nif_buyer": "", "iva_amount": "", "nif_seller": "123"}


class OrientationSelectionTests(unittest.TestCase):
    def test_readable_prediction_scores_higher_than_garbage(self) -> None:
        self.assertGreater(plausibility_score(GOOD), plausibility_score(GARBAGE))
        self.assertEqual(plausibility_score({}), 0)


if __name__ == "__main__":
    unittest.main()
