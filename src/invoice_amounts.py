"""One parser for the money amounts the model reads.

Receipts print amounts in the Portuguese way (``1.234,56``) and the model
sometimes answers in the English way (``1,234.56``); credit notes and
discounts carry a sign, sometimes after the number (``2,00-``), and the model
may keep the currency (``12,30 €``, ``EUR 12.30``). ``parse_amount`` turns all
of these into a ``Decimal``; ``format_amount`` writes it back as talão shows it
(comma, two decimals, no thousands separator).

A single separator followed by exactly three digits (``1.234``, ``0,278``) is
ambiguous: a thousands separator, or three decimals. ``three_decimals`` picks
the reading: ``"decimal"`` (the default, as the item lines were always read),
``"thousands"``, or ``"reject"`` (None), which totals use so that an unsure
reading is not taken for a sure one.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_CURRENCY = re.compile(r"(?i)\b(?:eur|euros?)\b|€")
# Spaces, no-break and thin spaces, and the apostrophe some printers use for thousands.
_IGNORED = re.compile(r"[\s   ']")
_NUMBER = re.compile(r"\d[\d.,]*")
_TAX_CODE = re.compile(r"(?<=\d)\(?[A-Za-z]\)?$")
_MINUS = "-−–"  # hyphen, minus sign, en dash
THREE_DECIMALS = ("decimal", "thousands", "reject")


def parse_amount(value: object, *, three_decimals: str = "decimal") -> Decimal | None:
    """``"1.234,56"``, ``"1,234.56"``, ``"12,30 €"``, ``"2,00-"``, ``"(5,00)"`` -> Decimal; else None."""

    if three_decimals not in THREE_DECIMALS:
        raise ValueError(f"three_decimals must be one of {THREE_DECIMALS}")
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    text = _IGNORED.sub("", _CURRENCY.sub("", str(value or "")))
    # A VAT letter printed after a line value ("1,29 A", "1,29 (B)").
    text = _TAX_CODE.sub("", text)
    if not text:
        return None
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    if text[:1] in _MINUS or text[:1] == "+":
        negative, text = negative or text[:1] in _MINUS, text[1:]
    elif text[-1:] in _MINUS:
        negative, text = True, text[:-1]
    if not _NUMBER.fullmatch(text):
        return None
    canonical = _canonical_number(text.rstrip(".,"), three_decimals)
    if canonical is None:
        return None
    try:
        amount = Decimal(canonical)
    except InvalidOperation:
        return None
    return -amount if negative and amount else amount


def _canonical_number(text: str, three_decimals: str) -> str | None:
    """Digits with ``.`` and ``,`` -> a plain ``1234.56``; None when the grouping is impossible."""

    commas, dots = text.count(","), text.count(".")
    if commas and dots:
        decimal_mark = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal_mark == "," else ","
        integer, fraction = text.rsplit(decimal_mark, 1)
        if decimal_mark in integer or not _valid_groups(integer, thousands):
            return None
        return f"{integer.replace(thousands, '')}.{fraction}"
    if not commas and not dots:
        return text
    mark = "," if commas else "."
    if commas + dots > 1:  # the same mark more than once: thousands (1.234.567)
        return text.replace(mark, "") if _valid_groups(text, mark) else None
    integer, fraction = text.split(mark)
    if len(fraction) == 3 and three_decimals != "decimal":
        if three_decimals == "reject":
            return None
        return integer + fraction
    return f"{integer}.{fraction}"


def _valid_groups(integer: str, separator: str) -> bool:
    """``1.234.567``: a first group of 1-3 digits, then groups of exactly three."""

    groups = integer.split(separator)
    if not groups[0]:
        return False
    if len(groups) == 1:
        return True
    return len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:])


def format_amount(value: Decimal | None) -> str:
    """Decimal("1234.5") -> ``"1234,50"``; None -> ``""``."""

    return "" if value is None else f"{value.quantize(Decimal('0.01'))}".replace(".", ",")
