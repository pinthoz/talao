from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from invoice_orientation import (
    apply_rotation,
    orientation_candidates,
    plausibility_score,
    predict_with_orientation,
)


GOOD = {
    "company": "Continente", "date": "2026-04-17", "address": "Rua A",
    "total": "51,24", "invoice_number": "FS 1/2", "nif_buyer": "",
    "iva_amount": "9,58", "nif_seller": "502011475",
}
GARBAGE = {"company": "", "date": "2026-19-77", "address": "", "total": "",
           "invoice_number": "", "nif_buyer": "", "iva_amount": "", "nif_seller": "123"}


def marked_landscape() -> Image.Image:
    image = Image.new("RGB", (40, 20), "white")
    image.putpixel((0, 0), (255, 0, 0))  # top-left marker
    return image


class OrientationCandidateTests(unittest.TestCase):
    def test_portrait_photo_is_a_single_unrotated_candidate(self) -> None:
        candidates = orientation_candidates(Image.new("RGB", (20, 40)))
        self.assertEqual([rotation for rotation, _ in candidates], [0])

    def test_landscape_photo_offers_both_upright_turns(self) -> None:
        candidates = orientation_candidates(marked_landscape())
        self.assertEqual([rotation for rotation, _ in candidates], [90, 270])
        ccw, cw = candidates[0][1], candidates[1][1]
        self.assertEqual(ccw.size, (20, 40))
        # Counter-clockwise moves the top-left corner to the bottom-left.
        self.assertEqual(ccw.getpixel((0, 39)), (255, 0, 0))
        self.assertEqual(cw.getpixel((19, 0)), (255, 0, 0))

    def test_exif_orientation_is_applied_before_the_shape_check(self) -> None:
        buffer = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6  # stored landscape, displayed portrait
        Image.new("RGB", (40, 20), "white").save(buffer, format="JPEG", exif=exif)
        buffer.seek(0)
        with Image.open(buffer) as handle:
            candidates = orientation_candidates(handle)
        self.assertEqual([(r, image.size) for r, image in candidates], [(0, (20, 40))])

    def test_none_and_exif_modes_never_turn_landscape_photos(self) -> None:
        for mode in ("none", "exif"):
            candidates = orientation_candidates(marked_landscape(), mode)
            self.assertEqual([(r, image.size) for r, image in candidates], [(0, (40, 20))])
        with self.assertRaises(ValueError):
            orientation_candidates(marked_landscape(), "sideways")

    def test_apply_rotation_repeats_the_selected_turn(self) -> None:
        image = marked_landscape()
        self.assertIs(apply_rotation(image, 0), image)
        self.assertEqual(apply_rotation(image, 270).getpixel((19, 0)), (255, 0, 0))
        with self.assertRaises(ValueError):
            apply_rotation(image, 45)


class OrientationSelectionTests(unittest.TestCase):
    def test_readable_prediction_scores_higher_than_garbage(self) -> None:
        self.assertGreater(plausibility_score(GOOD), plausibility_score(GARBAGE))
        self.assertEqual(plausibility_score({}), 0)

    def test_selects_the_more_plausible_turn_and_records_the_audit(self) -> None:
        candidates = orientation_candidates(marked_landscape())
        outputs = {90: GARBAGE, 270: GOOD}

        def predict(image: Image.Image, **_: object) -> dict:
            rotation = 90 if image.getpixel((0, 39)) == (255, 0, 0) else 270
            return {"prediction": outputs[rotation]}

        result = predict_with_orientation(predict, candidates)
        self.assertEqual(result["prediction"], GOOD)
        self.assertEqual(result["orientation"]["rotation_ccw"], 270)
        self.assertEqual(len(result["orientation"]["candidates"]), 2)

    def test_ties_keep_the_default_counter_clockwise_turn(self) -> None:
        candidates = orientation_candidates(marked_landscape())
        result = predict_with_orientation(lambda image, **_: {"prediction": dict(GOOD)}, candidates)
        self.assertEqual(result["orientation"]["rotation_ccw"], 90)

    def test_portrait_photo_calls_the_model_once(self) -> None:
        calls = []

        def predict(image: Image.Image, **kwargs: object) -> dict:
            calls.append(kwargs)
            return {"prediction": GOOD}

        result = predict_with_orientation(predict, orientation_candidates(Image.new("RGB", (20, 40))), model="m")
        self.assertEqual(calls, [{"model": "m"}])
        self.assertEqual(result["orientation"]["rotation_ccw"], 0)


if __name__ == "__main__":
    unittest.main()
