import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_doc_orientation import DocOrientationClassifier  # noqa: E402


class FixedClassifier(DocOrientationClassifier):
    """The policy alone, with probabilities for labels 0, 90, 180, 270 given."""

    def __init__(self, probabilities):  # no ONNX session
        self.fixed = np.array(probabilities, dtype=np.float64)

    def probabilities(self, image):
        return self.fixed


LANDSCAPE = Image.new("RGB", (40, 30))
PORTRAIT = Image.new("RGB", (30, 40))


class UprightTurnTest(unittest.TestCase):
    def test_landscape_takes_the_likelier_quarter_turn(self):
        self.assertEqual(FixedClassifier([0.5, 0.1, 0.0, 0.4]).upright_turn(LANDSCAPE)["rotation_ccw"], 270)
        self.assertEqual(FixedClassifier([0.0, 0.7, 0.0, 0.3]).upright_turn(LANDSCAPE)["rotation_ccw"], 90)

    def test_landscape_confidence_is_relative_to_the_two_quarter_turns(self):
        answer = FixedClassifier([0.5, 0.1, 0.0, 0.4]).upright_turn(LANDSCAPE)
        self.assertAlmostEqual(answer["confidence"], 0.8)

    def test_portrait_is_never_given_a_quarter_turn(self):
        self.assertEqual(FixedClassifier([0.05, 0.0, 0.0, 0.95]).upright_turn(PORTRAIT)["rotation_ccw"], 0)

    def test_portrait_is_flipped_only_when_surely_upside_down(self):
        self.assertEqual(FixedClassifier([0.04, 0.0, 0.95, 0.01]).upright_turn(PORTRAIT)["rotation_ccw"], 180)
        self.assertEqual(FixedClassifier([0.4, 0.0, 0.6, 0.0]).upright_turn(PORTRAIT)["rotation_ccw"], 0)


if __name__ == "__main__":
    unittest.main()
