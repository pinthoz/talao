"""Validation and crop selection for a focused invoice-total inference pass."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable

from PIL import Image


_CURRENCY_WORDS = re.compile(r"(?i)\b(?:eur|euro|euros)\b|€")
_ALLOWED_AMOUNT = re.compile(r"^[0-9][0-9.,'\s]*$")


@dataclass(frozen=True)
class TotalCandidate:
    crop: str
    raw_output: str
    value: str
    normalized: str | None


def normalize_total(value: object) -> str | None:
    """Return a Portuguese-style monetary value, or None when it is unsafe.

    A single separator followed by three digits is deliberately rejected as
    ambiguous (for example ``75.000``). This causes a focused second pass
    instead of silently interpreting a possible OCR error as a valid total.
    """

    text = _CURRENCY_WORDS.sub("", str(value or "")).strip()
    if not text or not _ALLOWED_AMOUNT.fullmatch(text):
        return None
    compact = re.sub(r"[\s']", "", text)
    if not compact or not any(character.isdigit() for character in compact):
        return None

    comma_count = compact.count(",")
    dot_count = compact.count(".")
    decimal_separator: str | None = None

    if comma_count and dot_count:
        decimal_separator = "," if compact.rfind(",") > compact.rfind(".") else "."
    elif comma_count == 1:
        decimals = len(compact.rsplit(",", 1)[1])
        if decimals in (1, 2):
            decimal_separator = ","
        elif decimals == 3:
            return None
    elif comma_count > 1:
        return None
    elif dot_count == 1:
        decimals = len(compact.rsplit(".", 1)[1])
        if decimals in (1, 2):
            decimal_separator = "."
        elif decimals == 3:
            return None
    elif dot_count > 1:
        return None

    if decimal_separator:
        integer_part, fraction = compact.rsplit(decimal_separator, 1)
        integer_part = integer_part.replace(",", "").replace(".", "")
        if not integer_part or not fraction.isdigit() or len(fraction) not in (1, 2):
            return None
        canonical = f"{integer_part}.{fraction.ljust(2, '0')}"
    else:
        canonical = compact.replace(",", "").replace(".", "")

    try:
        amount = Decimal(canonical)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999.99"):
        return None

    integer, _, fraction = format(amount, "f").partition(".")
    integer = str(int(integer))
    return f"{integer},{fraction[:2].ljust(2, '0')}" if fraction else integer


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
