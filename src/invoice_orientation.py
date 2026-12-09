"""How plausible a reading of a photo is, to choose a landscape photo's turn.

Training stores every manual photograph upright in portrait orientation, so a
landscape photo must be turned 90 or 270 degrees (in the V20 manual catalog
9 of 21 needed 270). When the orientation classifier is unsure, app/engine.py
reads both turns and keeps the reading whose fields are most plausible: an
upside-down or sideways photo yields empty or malformed fields.
"""

from __future__ import annotations

from typing import Any, Mapping

from invoice_amounts import parse_amount
from invoice_dates import is_valid_date
from invoice_nif_fallback import normalize_nif


def plausibility_score(prediction: Mapping[str, Any]) -> int:
    """Score how readable a prediction looks; upside-down photos score low."""

    score = 0
    total = parse_amount(prediction.get("total"))
    iva = parse_amount(prediction.get("iva_amount"))
    if total is not None and total > 0:
        score += 2
    if iva is not None and iva >= 0 and (total is None or iva < total):
        score += 1
    if is_valid_date(prediction.get("date")):
        score += 2
    if normalize_nif(prediction.get("nif_seller")):
        score += 2
    if normalize_nif(prediction.get("nif_buyer")):
        score += 1
    for field in ("company", "address", "invoice_number"):
        if str(prediction.get(field) or "").strip():
            score += 1
    return score
