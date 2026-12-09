"""The invoice date as YYYY-MM-DD, which the page and /v1 expect.

The prompt asks the model for YYYY-MM-DD, but it sometimes copies the date as
printed: 01/05/2024, 01-05-2024, 01.05.24, 1 mai 2024. ``normalize_date``
turns those into 2024-05-01 and leaves anything else as it came, so a
misreading stays visible (and editable) instead of becoming a wrong date.

Portuguese receipts print the day first; a year-first date is read as
year-month-day. A two-digit year is 20YY. The year must be plausible for a
receipt: from 1990 to next year; outside that, the text is left alone.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

EARLIEST_YEAR = 1990
_MONTHS = {
    "jan": 1, "fev": 2, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "mai": 5, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "aug": 8, "set": 9, "sep": 9, "out": 10, "oct": 10, "nov": 11, "dez": 12, "dec": 12,
}
_SEP = r"\s*[-/.]\s*"
# An optional time after the date ("2024-05-01 12:30", "01/05/2024 12:30:05").
_TIME = r"(?:[\st,]+\d{1,2}[:h]\d{2}(?::\d{2})?)?"
_YEAR_FIRST = re.compile(rf"(\d{{4}}){_SEP}(\d{{1,2}}){_SEP}(\d{{1,2}}){_TIME}")
_DAY_FIRST = re.compile(rf"(\d{{1,2}}){_SEP}(\d{{1,2}}){_SEP}(\d{{4}}|\d{{2}}){_TIME}")
_MONTH_NAME = re.compile(rf"(\d{{1,2}})(?:\s+de\s+|\s*[-/. ]\s*)([a-z]{{3}})[a-z]*\.?(?:\s+de\s+|\s*[-/. ]\s*)(\d{{4}}|\d{{2}}){_TIME}")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


def _year(text: str, today: date) -> int | None:
    year = int(text)
    if len(text) == 2:
        year += 2000
    return year if EARLIEST_YEAR <= year <= today.year + 1 else None


def parse_date(value: object, *, today: date | None = None) -> date | None:
    """The date in a receipt's date text, or None when it is not a plausible one."""

    text = _plain(" ".join(str(value or "").split()))
    if not text:
        return None
    today = today or date.today()
    if match := _YEAR_FIRST.fullmatch(text):
        year_text, month_text, day_text = match.groups()
        month: int | None = int(month_text)
    elif match := _DAY_FIRST.fullmatch(text):
        day_text, month_text, year_text = match.groups()
        month = int(month_text)
    elif match := _MONTH_NAME.fullmatch(text):
        day_text, month_name, year_text = match.groups()
        month = _MONTHS.get(month_name)
    else:
        return None
    year = _year(year_text, today)
    if year is None or month is None:
        return None
    try:
        return date(year, month, int(day_text))
    except ValueError:
        return None


def normalize_date(value: object, *, today: date | None = None) -> str:
    """``"01/05/2024"`` -> ``"2024-05-01"``; text that is not a plausible date comes back unchanged."""

    parsed = parse_date(value, today=today)
    return parsed.isoformat() if parsed else str(value or "")


def is_valid_date(value: object) -> bool:
    return parse_date(value) is not None
