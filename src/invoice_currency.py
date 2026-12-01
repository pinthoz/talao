"""Conservative ISO currency normalization for invoice predictions."""

from __future__ import annotations

import re


_SYMBOLS = {
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
    "₺": "TRY",
    "₫": "VND",
    "₦": "NGN",
    "₱": "PHP",
    "₪": "ILS",
    "₴": "UAH",
    "฿": "THB",
    "₡": "CRC",
}

_DOLLAR_PREFIXES = {
    "US$": "USD",
    "C$": "CAD",
    "CA$": "CAD",
    "A$": "AUD",
    "AU$": "AUD",
    "NZ$": "NZD",
    "S$": "SGD",
    "SG$": "SGD",
    "HK$": "HKD",
    "MX$": "MXN",
    "R$": "BRL",
}

_WORD_CODES = {
    "EURO": "EUR", "EUROS": "EUR",
    "POUND": "GBP", "POUNDS": "GBP", "STERLING": "GBP",
    "YEN": "JPY", "YUAN": "CNY",
}


def normalize_currency(value: object, *, amount_text: object = "") -> str:
    """Return a three-letter code, or empty when a symbol is ambiguous.

    A model-supplied ISO code is accepted; the amount is only consulted when
    that field is empty. A bare dollar or yen symbol is intentionally not
    assigned a country.
    """
    candidate = str(value or "").strip().upper()
    if candidate in _DOLLAR_PREFIXES:
        return _DOLLAR_PREFIXES[candidate]
    if candidate in _WORD_CODES:
        return _WORD_CODES[candidate]
    if candidate in _SYMBOLS:
        return _SYMBOLS[candidate]
    if re.fullmatch(r"[A-Z]{3}", candidate):
        return candidate
    if candidate:
        return ""

    amount = str(amount_text or "").strip().upper()
    for prefix, code in sorted(_DOLLAR_PREFIXES.items(), key=lambda item: -len(item[0])):
        if prefix in amount:
            return code
    for symbol, code in _SYMBOLS.items():
        if symbol in amount:
            return code
    match = re.search(r"(?<![A-Z])([A-Z]{3})(?![A-Z])", amount)
    if match and match.group(1) not in {"VAT", "TAX", "POS"}:
        return match.group(1)
    return ""
