"""Focused extraction and deterministic summation of invoice VAT components."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable

from PIL import Image


IVA_SYSTEM_PROMPT = (
    "És um sistema especializado em ler tabelas de IVA de faturas portuguesas. "
    "Responde apenas com JSON válido e não inventes valores."
)

IVA_USER_PROMPT = (
    "Lê a tabela/resumo de IVA e devolve uma linha por cada taxa no formato "
    "{\"iva_rows\":[{\"rate\":\"13,00\",\"base\":\"63,27\",\"iva\":\"8,23\"}]}. "
    "Numa fatura portuguesa continental existem no máximo três linhas: 6%, 13% e "
    "23%; devolve cada taxa no máximo uma vez. "
    "rate é a taxa percentual, base é a base tributável/incidência e iva é apenas "
    "o imposto dessa linha. Não uses valor com IVA, total da linha ou total da "
    "fatura. Mantém cada linha uma única vez e não faças a soma. Usa strings vazias "
    "para rate ou base quando essas colunas não estiverem visíveis, mas só devolve "
    "a linha quando a taxa e a base estiverem visíveis; se apenas a coluna iva estiver "
    "pouco legível, deixa iva vazio porque o programa calcula taxa × base. Se nem a "
    "taxa nem a base estiverem visíveis, devolve {\"iva_rows\":[]}."
)

_AMOUNT = re.compile(r"^[0-9]+(?:[.,][0-9]{1,2})?$")
_IVA_TOLERANCE = Decimal("0.03")
PORTUGAL_MAINLAND_IVA_RATES = {
    Decimal("6.00"),
    Decimal("13.00"),
    Decimal("23.00"),
}
MAX_IVA_ROWS = 3
_PARTIAL_RATE_BASE = re.compile(
    r'"rate"\s*:\s*"([^"]*)"\s*,\s*"base"\s*:\s*"([^"]*)"',
    flags=re.I,
)


@dataclass(frozen=True)
class IvaCandidate:
    crop: str
    raw_output: str
    components: tuple[str, ...]
    total: str | None


@dataclass(frozen=True)
class IvaRow:
    rate: str
    base: str
    iva: str


def iva_prompt_messages() -> list[dict[str, object]]:
    return [
        {"role": "system", "content": [{"type": "text", "text": IVA_SYSTEM_PROMPT}]},
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": IVA_USER_PROMPT},
            ],
        },
    ]


def normalize_iva_component(value: object) -> Decimal | None:
    text = str(value or "").strip().replace(" ", "")
    if not _AMOUNT.fullmatch(text):
        return None
    try:
        amount = Decimal(text.replace(",", "."))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999.99"):
        return None
    return amount.quantize(Decimal("0.01"))


def normalize_iva_rate(value: object) -> Decimal | None:
    """Accept an optional percent sign only in the VAT-rate column."""

    text = str(value or "").strip()
    if text.endswith("%"):
        text = text[:-1].strip()
    return normalize_iva_component(text)


def format_iva_amount(amount: Decimal) -> str:
    return format(amount.quantize(Decimal("0.01")), ".2f").replace(".", ",")


def parse_iva_components(text: str, *, require_rows: bool = False) -> tuple[str, ...]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        return ()
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        if require_rows:
            partial_rows = [
                {"rate": rate, "base": base, "iva": ""}
                for rate, base in _PARTIAL_RATE_BASE.findall(cleaned)
            ]
            return tuple(
                row.iva
                for row in parse_iva_rows_value(
                    partial_rows, require_rate_base=True
                )
            )
        return ()
    if not isinstance(value, dict):
        return ()
    rows = value.get("iva_rows")
    if rows is not None:
        return tuple(
            row.iva
            for row in parse_iva_rows_value(rows, require_rate_base=require_rows)
        )
    if require_rows:
        return ()
    components = value.get("iva_components", [])
    if not isinstance(components, list) or len(components) > MAX_IVA_ROWS:
        return ()
    normalized: list[str] = []
    for component in components:
        amount = normalize_iva_component(component)
        if amount is None:
            return ()
        if amount > 0:
            normalized.append(format_iva_amount(amount))
    return tuple(normalized)


def parse_iva_rows_value(
    value: object, *, require_rate_base: bool = False
) -> tuple[IvaRow, ...]:
    """Validate structured VAT rows and reject likely column confusions."""

    if not isinstance(value, list) or len(value) > MAX_IVA_ROWS:
        return ()
    rows: list[IvaRow] = []
    observed_rates: set[Decimal] = set()
    for raw_row in value:
        if not isinstance(raw_row, dict):
            return ()
        rate_text = str(raw_row.get("rate") or "").strip()
        base_text = str(raw_row.get("base") or "").strip()
        rate = normalize_iva_rate(rate_text) if rate_text else None
        base = normalize_iva_component(base_text) if base_text else None
        iva = normalize_iva_component(raw_row.get("iva"))
        if (rate is None) != (base is None):
            return ()
        if require_rate_base and (rate is None or base is None):
            return ()
        if rate is not None and base is not None:
            if rate not in PORTUGAL_MAINLAND_IVA_RATES or rate in observed_rates:
                return ()
            observed_rates.add(rate)
            expected = (base * rate / Decimal("100")).quantize(Decimal("0.01"))
            if iva is None or iva <= 0 or abs(expected - iva) > _IVA_TOLERANCE:
                iva = expected
        elif iva is None or iva <= 0:
            return ()
        rows.append(
            IvaRow(
                rate=format_iva_amount(rate) if rate is not None else "",
                base=format_iva_amount(base) if base is not None else "",
                iva=format_iva_amount(iva),
            )
        )
    return tuple(rows)


def sum_iva_components(components: Iterable[str]) -> str | None:
    values = [normalize_iva_component(component) for component in components]
    if not values or any(value is None for value in values):
        return None
    total = sum((value for value in values if value is not None), Decimal("0"))
    return format_iva_amount(total) if total > 0 else None


def iva_crops(image: Image.Image) -> dict[str, Image.Image]:
    """Overlapping crops covering the usual VAT-summary locations."""

    width, height = image.size
    regions = {
        "full": (0.0, 0.0, 1.0, 1.0),
        "middle": (0.0, 0.25, 1.0, 0.78),
        "middle_lower": (0.0, 0.40, 1.0, 0.92),
        "lower": (0.0, 0.55, 1.0, 1.0),
    }
    return {
        name: image.crop(
            (
                round(width * left),
                round(height * top),
                round(width * right),
                round(height * bottom),
            )
        )
        for name, (left, top, right, bottom) in regions.items()
    }


def iva_fast_crop(image: Image.Image) -> Image.Image:
    """Zoom the band where Portuguese receipts usually print the VAT summary."""

    width, height = image.size
    return image.crop((0, round(height * 0.35), width, round(height * 0.72)))


def select_iva_candidate(
    candidates: Iterable[IvaCandidate], min_agreement: int = 2
) -> tuple[str | None, int]:
    totals = [candidate.total for candidate in candidates if candidate.total]
    if not totals:
        return None, 0
    selected, agreement = Counter(totals).most_common(1)[0]
    return (selected if agreement >= min_agreement else None), agreement
