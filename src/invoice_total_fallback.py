"""Validation and crop selection for a focused invoice-total inference pass."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from PIL import Image

from invoice_amounts import format_amount, parse_amount


_MAX_TOTAL = Decimal("999999999.99")


@dataclass(frozen=True)
class TotalCandidate:
    crop: str
    raw_output: str
    value: str
    normalized: str | None


def normalize_total(value: object) -> str | None:
    """Return the total as ``1234,56``, or None when it is unsafe.

    A single separator followed by three digits is deliberately rejected as
    ambiguous (for example ``75.000``). This causes a focused second pass
    instead of silently interpreting a possible OCR error as a valid total.
    Credit notes keep their sign (``-12,30``); zero is not a total.
    """

    amount = parse_amount(value, three_decimals="reject")
    if amount is None or amount == 0 or abs(amount) > _MAX_TOTAL:
        return None
    return format_amount(amount)


def total_invalid_reason(value: object) -> str | None:
    if not str(value or "").strip():
        return "empty"
    if normalize_total(value) is None:
        return "invalid_format"
    return None


def total_crops(image: Image.Image) -> list[tuple[str, Image.Image]]:
    """Return overlapping regions so totals near the top, centre or bottom survive."""

    width, height = image.size
    regions = (
        ("full", (0.0, 0.0, 1.0, 1.0)),
        ("upper", (0.0, 0.0, 1.0, 0.65)),
        ("middle", (0.0, 0.25, 1.0, 0.75)),
        ("lower", (0.0, 0.45, 1.0, 1.0)),
    )
    result: list[tuple[str, Image.Image]] = []
    for name, (left, top, right, bottom) in regions:
        box = (
            round(width * left),
            round(height * top),
            round(width * right),
            round(height * bottom),
        )
        result.append((name, image.crop(box)))
    return result


def select_total_candidate(
    candidates: Iterable[TotalCandidate], min_agreement: int = 2
) -> tuple[str | None, int]:
    valid = [candidate.normalized for candidate in candidates if candidate.normalized]
    if not valid:
        return None, 0
    counts = Counter(valid)
    value, agreement = counts.most_common(1)[0]
    if agreement < min_agreement:
        return None, agreement
    return value, agreement
