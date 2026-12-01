"""Focused validation and recovery helpers for invoice numbers."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

from PIL import Image

from invoice_nif_fallback import normalize_nif


INVOICE_NUMBER_SYSTEM_PROMPT = (
    "És um especialista em faturas portuguesas. Responde apenas com JSON válido, "
    "sem explicações, e não inventes valores."
)

INVOICE_NUMBER_USER_PROMPT = (
    "Extrai exclusivamente o número identificador da fatura ou recibo desta região. "
    "Procura rótulos como Fatura, Fatura/Recibo, Documento, Doc., FT, FR, FS ou VD. "
    "Preserva séries, letras, barras, hífenes e espaços pertencentes ao número. "
    "Não uses NIF/NIPC, ATCUD, certificado, transação, terminal, caixa, operador, "
    "data ou montante. Devolve exatamente {\"invoice_number\":\"\"}; usa uma "
    "string vazia quando não houver evidência visível."
)

_ALLOWED = re.compile(r"^[\wÀ-ÿ()/.\- ]{2,48}$", re.UNICODE)
_EXCLUDED_WORDS = re.compile(
    r"(?i)\b(?:ATCUD|NIF|NIPC|CONTRIBUINTE|CERTIFICADO|TRANSA(?:C|Ç)[AÃ]O|"
    r"TERMINAL|CAIXA|OPERADOR|TOTAL|IVA)\b"
)
_DATE = re.compile(r"^\d{2,4}[-/.]\d{1,2}[-/.]\d{1,4}$")
_AMOUNT = re.compile(r"^\d+[,.]\d{2}\s*(?:EUR|€)?$", re.I)


@dataclass(frozen=True)
class InvoiceNumberCandidate:
    crop: str
    raw_output: str
    value: str
    normalized: str | None


def normalize_invoice_number(value: object) -> str | None:
    text = " ".join(str(value or "").strip().split())
    if not text or not _ALLOWED.fullmatch(text) or not any(ch.isdigit() for ch in text):
        return None
    if _EXCLUDED_WORDS.search(text) or _DATE.fullmatch(text) or _AMOUNT.fullmatch(text):
        return None
    if normalize_nif(text) is not None:
        return None
    return text


def invoice_number_invalid_reason(value: object) -> str | None:
    if not str(value or "").strip():
        return "empty"
    if normalize_invoice_number(value) is None:
        return "invalid_format"
    return None


def invoice_number_crops(image: Image.Image) -> dict[str, Image.Image]:
    width, height = image.size

    def crop(top: float, bottom: float) -> Image.Image:
        return image.crop((0, round(height * top), width, round(height * bottom)))

    return {
        "header": crop(0.0, 0.45),
        "upper": crop(0.05, 0.65),
        "middle": crop(0.20, 0.78),
    }


def invoice_number_prompt_messages() -> list[dict[str, Any]]:
    return [
        {
            "role": "system",
            "content": [{"type": "text", "text": INVOICE_NUMBER_SYSTEM_PROMPT}],
        },
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": INVOICE_NUMBER_USER_PROMPT},
            ],
        },
    ]


def parse_invoice_number_output(text: str) -> str:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        return ""
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return ""
    if not isinstance(value, dict):
        return ""
    return " ".join(str(value.get("invoice_number", "") or "").strip().split())


def select_invoice_number_candidate(
    candidates: Iterable[InvoiceNumberCandidate], min_agreement: int = 2
) -> tuple[str | None, int]:
    values = [item.normalized for item in candidates if item.normalized]
    if not values:
        return None, 0
    display_by_key: dict[str, str] = {}
    keys = []
    for value in values:
        key = value.casefold()
        keys.append(key)
        display_by_key.setdefault(key, value)
    key, agreement = Counter(keys).most_common(1)[0]
    return (display_by_key[key] if agreement >= min_agreement else None), agreement
