"""Portrait normalization for invoice photographs at inference time.

Training stores every manual photograph upright in portrait orientation (see
scripts/build_qwen_v20_manual_dataset.py). Inference applies the same policy:
EXIF orientation first, then a 90-degree turn for landscape photographs.

A landscape photograph has two possible upright turns, and in the V20 manual
catalog 9 of 21 landscape photos needed 270 degrees rather than 90. The
direction is therefore chosen by running the model on both turns and keeping
the prediction whose fields are most plausible. Portrait photographs cost a
single model call, exactly as before.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping

from PIL import Image, ImageOps

from invoice_nif_fallback import normalize_nif


ORIENTATION_MODES = ("portrait", "exif", "none")
_TRANSPOSE = {90: Image.Transpose.ROTATE_90, 270: Image.Transpose.ROTATE_270}


def orientation_candidates(image: Image.Image, mode: str = "portrait") -> list[tuple[int, Image.Image]]:
    """Return ``(rotation_ccw, RGB image)`` candidates in preference order."""

    if mode not in ORIENTATION_MODES:
        raise ValueError(f"orientation mode must be one of {ORIENTATION_MODES}")
    if mode == "none":
        return [(0, image.convert("RGB"))]
    upright = ImageOps.exif_transpose(image).convert("RGB")
    if mode == "exif" or upright.width <= upright.height:
        return [(0, upright)]
    return [(rotation, upright.transpose(_TRANSPOSE[rotation])) for rotation in (90, 270)]


def apply_rotation(image: Image.Image, rotation_ccw: int) -> Image.Image:
    """Repeat the turn recorded in a prediction's ``orientation`` audit."""

    if not rotation_ccw:
        return image
    if rotation_ccw not in _TRANSPOSE:
        raise ValueError(f"Unsupported rotation: {rotation_ccw}")
    return image.transpose(_TRANSPOSE[rotation_ccw])


def _amount(value: Any) -> Decimal | None:
    text = re.sub(r"[^\d,.-]", "", str(value or ""))
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _valid_date(value: Any) -> bool:
    text = str(value or "").strip()
    for pattern, order in ((r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", (0, 1, 2)),
                           (r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", (2, 1, 0))):
        match = re.fullmatch(pattern, text)
        if match:
            parts = [int(part) for part in match.groups()]
            try:
                date(parts[order[0]], parts[order[1]], parts[order[2]])
                return True
            except ValueError:
                return False
    return False


def plausibility_score(prediction: Mapping[str, Any]) -> int:
    """Score how readable a prediction looks; upside-down photos score low."""

    score = 0
    total = _amount(prediction.get("total"))
    iva = _amount(prediction.get("iva_amount"))
    if total is not None and total > 0:
        score += 2
    if iva is not None and iva >= 0 and (total is None or iva < total):
        score += 1
    if _valid_date(prediction.get("date")):
        score += 2
    if normalize_nif(prediction.get("nif_seller")):
        score += 2
    if normalize_nif(prediction.get("nif_buyer")):
        score += 1
    for field in ("company", "address", "invoice_number"):
        if str(prediction.get(field) or "").strip():
            score += 1
    return score


def predict_with_orientation(
    predict: Callable[..., dict[str, Any]],
    candidates: list[tuple[int, Image.Image]],
    **kwargs: Any,
) -> dict[str, Any]:
    """Run ``predict(image=..., **kwargs)`` per candidate and keep the most plausible."""

    if not candidates:
        raise ValueError("At least one orientation candidate is required")
    scored = []
    for rotation, image in candidates:
        result = predict(image=image, **kwargs)
        scored.append((plausibility_score(result.get("prediction") or {}), rotation, result))
    # max() keeps the first candidate on ties, so 90 degrees wins an even score.
    score, rotation, best = max(scored, key=lambda item: item[0])
    best["orientation"] = {
        "rotation_ccw": rotation,
        "candidates": [{"rotation_ccw": r, "plausibility": s} for s, r, _ in scored],
        "selected_plausibility": score,
    }
    return best
