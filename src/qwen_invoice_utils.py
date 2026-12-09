"""The fields prompt and the parsing of its answer (Qwen3-VL invoice extraction).

The training dataset, collator and the prompts of the other training tasks
are in the training repository, sm-fine-tuning.
"""

from __future__ import annotations

import json
import re
from typing import Any

FIELDS = (
    "company",
    "date",
    "address",
    "total",
    "invoice_number",
    "nif_buyer",
    "iva_amount",
    "nif_seller",
)

LEGACY_SYSTEM_PROMPT = (
    "És um sistema de extração de dados de faturas. Responde exclusivamente com "
    "um objeto JSON válido, sem Markdown nem explicações. Não inventes valores. "
    "Quando um campo não estiver visível, usa uma string vazia. Normaliza date para "
    "YYYY-MM-DD e total e iva_amount para vírgula com duas casas decimais. "
    "iva_amount é a soma total do IVA do documento; quando existirem várias taxas, "
    "soma as respetivas parcelas. Preserva o texto observado nos restantes campos."
)

SYSTEM_PROMPT = (
    "És um sistema de extração de dados de faturas. Responde exclusivamente com "
    "um objeto JSON válido, sem Markdown nem explicações. Não inventes valores. "
    "Quando um campo não estiver visível, usa uma string vazia. Normaliza date para "
    "YYYY-MM-DD e total e iva_amount para vírgula com duas casas decimais. "
    "iva_amount é a soma total do IVA do documento; quando existirem várias taxas, "
    "soma as respetivas parcelas. company é o nome comercial principal que identifica "
    "o emissor: quando existir uma marca explícita, preserva a marca completa tal como "
    "está impressa; caso contrário usa a entidade legal. Não uses como company a filial, "
    "o centro comercial, a cidade, a morada ou apenas uma localização; "
    "address é apenas a morada do vendedor e não inclui conservatória, capital social "
    "ou outros textos legais. nif_seller é o NIF/NIPC do emissor, normalmente junto "
    "ao cabeçalho e à empresa. nif_buyer é o NIF do cliente/adquirente, normalmente "
    "num bloco Cliente, Adquirente, Nome ou Morada. invoice_number é o identificador "
    "da fatura/recibo; não uses ATCUD, certificado, transação, terminal, caixa, data "
    "ou NIF. Preserva o texto observado nos restantes campos."
)

USER_PROMPT = (
    "Extrai desta fatura exatamente estes campos: company, date, address, total, "
    "invoice_number, nif_buyer, iva_amount e nif_seller. Inclui sempre as oito "
    "chaves e não acrescentes outras."
)

SYSTEM_PROMPT_V3 = (
    SYSTEM_PROMPT
    + " Dá prioridade máxima a company e nif_seller. Distingue cuidadosamente a marca "
    "comercial do nome do operador e copia todos os nove dígitos do NIF do vendedor. "
    "Devolve as chaves pela ordem pedida; address é o campo de menor prioridade."
)

USER_PROMPT_V3 = (
    "Extrai desta fatura exatamente estes campos e por esta ordem: company, nif_seller, "
    "nif_buyer, invoice_number, date, total, iva_amount e address. Inclui sempre as oito "
    "chaves e não acrescentes outras."
)

SYSTEM_PROMPT_V4 = (
    "You extract fields from invoices and receipts in any language or country. "
    "Return only a valid JSON object. Copy visible evidence; never invent a value. "
    "Use an empty string when a field is not visible. date is the document date "
    "in YYYY-MM-DD. total and iva_amount use two decimal places with a comma; "
    "iva_amount is the sum of explicitly printed VAT/GST/sales-tax amounts, not "
    "a tax inferred from a rate or the total. currency is the three-letter ISO "
    "currency code of the amount charged (for example EUR, GBP, USD, CAD, AUD). "
    "Use the printed currency symbol or code and context; a bare $ is ambiguous "
    "without supporting country/currency evidence. Never assume EUR from the "
    "language or a previous document. company is the full seller brand, or the "
    "legal seller name if no brand is printed. address is the printed seller address. "
    "nif_seller and nif_buyer are the seller and buyer tax-registration IDs, "
    "including VAT numbers outside Portugal; do not apply Portuguese NIF rules "
    "to foreign IDs. invoice_number is a document invoice/receipt reference, not "
    "an order number, loyalty number, ATCUD, transaction ID or terminal ID. "
    "A consumer-final placeholder is not a buyer tax ID."
)

USER_PROMPT_V4 = (
    "Extract exactly these fields from this invoice or receipt: company, "
    "nif_seller, nif_buyer, invoice_number, date, total, currency, iva_amount, "
    "address. Include all nine keys as strings and no other keys."
)

SINGLE_PASS_IVA_SYSTEM_SUFFIX_V4 = (
    " Also include iva_rows for tax breakdown lines explicitly printed on the "
    "document. Each row has string keys rate, base and iva; use an empty list "
    "when there is no printed breakdown. Do not assume Portuguese tax rates."
)

SINGLE_PASS_USER_PROMPT_V4 = (
    "Extract company, nif_seller, nif_buyer, invoice_number, date, total, "
    "currency, iva_amount, iva_rows and address. Include all ten keys. "
    "iva_rows is a list of objects with string keys rate, base and iva."
)

SINGLE_PASS_IVA_SYSTEM_SUFFIX = (
    " Na mesma resposta inclui iva_rows: uma lista com no máximo três linhas da tabela "
    "de IVA continental (taxas 6%, 13% e 23%), usando em cada linha as strings rate, "
    "base e iva. Não confundas base tributável com imposto."
)

SINGLE_PASS_USER_PROMPT = (
    "Extrai desta fatura exatamente estas nove chaves: company, date, address, total, "
    "invoice_number, nif_buyer, iva_amount, nif_seller e iva_rows. iva_rows deve ter o "
    "formato [{\"rate\":\"6,00\",\"base\":\"10,14\",\"iva\":\"0,61\"}] e no máximo "
    "três linhas. Inclui sempre as nove chaves e não acrescentes outras."
)

SINGLE_PASS_USER_PROMPT_V3 = (
    "Extrai por esta ordem: company, nif_seller, nif_buyer, invoice_number, date, total, "
    "iva_amount, iva_rows e address. iva_rows contém no máximo três objetos com rate, "
    "base e iva, todos como strings; usa [] quando a tabela não estiver visível. Inclui "
    "sempre as nove chaves e não acrescentes outras."
)


def _field_text(value: Any) -> str:
    return "" if value is None else " ".join(str(value).split())


def canonical_target(target: dict[str, Any]) -> dict[str, str]:
    return {field: _field_text(target.get(field)) for field in FIELDS}


# One complete "key": "string" (or null) pair, for answers cut off mid-JSON.
_JSON_PAIR = re.compile(r'"(\w+)"\s*:\s*(?:"((?:[^"\\]|\\.)*)"|null\b)')


def _salvage_pairs(text: str, keys: tuple[str, ...]) -> dict[str, str]:
    """The complete top-level string fields of a truncated or malformed answer;
    the value cut off at the end (no closing quote) is left out."""

    found: dict[str, str] = {}
    for match in _JSON_PAIR.finditer(text):
        key, value = match.group(1), match.group(2)
        if key not in keys or key in found:
            continue
        try:
            found[key] = json.loads(f'"{value}"') if value is not None else ""
        except json.JSONDecodeError:
            continue
    return found


def prompt_messages(
    version: str = "v2", *, include_iva_rows: bool = False
) -> list[dict[str, Any]]:
    if version not in {"legacy", "v2", "v3", "v4"}:
        raise ValueError("version must be 'legacy', 'v2', 'v3', or 'v4'")
    system_prompt = {
        "legacy": LEGACY_SYSTEM_PROMPT,
        "v2": SYSTEM_PROMPT,
        "v3": SYSTEM_PROMPT_V3,
        "v4": SYSTEM_PROMPT_V4,
    }[version]
    user_prompt = {
        "legacy": USER_PROMPT,
        "v2": USER_PROMPT,
        "v3": USER_PROMPT_V3,
        "v4": USER_PROMPT_V4,
    }[version]
    if include_iva_rows:
        system_prompt += (
            SINGLE_PASS_IVA_SYSTEM_SUFFIX_V4
            if version == "v4" else SINGLE_PASS_IVA_SYSTEM_SUFFIX
        )
        user_prompt = {
            "legacy": SINGLE_PASS_USER_PROMPT,
            "v2": SINGLE_PASS_USER_PROMPT,
            "v3": SINGLE_PASS_USER_PROMPT_V3,
            "v4": SINGLE_PASS_USER_PROMPT_V4,
        }[version]
    return [
        {"role": "system", "content": [{"type": "text", "text": system_prompt}]},
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": user_prompt},
            ],
        },
    ]


def parse_json_output(
    text: str, *, extra_fields: tuple[str, ...] = ()
) -> dict[str, str]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    value: Any = None
    if start >= 0 and end > start:
        try:
            value = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            value = None
    if not isinstance(value, dict):
        # Cut off by max_new_tokens or otherwise broken: keep the fields that
        # came back whole instead of dropping all of them.
        value = _salvage_pairs(cleaned[max(start, 0):], (*FIELDS, *extra_fields))
    result = canonical_target(value)
    result.update({field: _field_text(value.get(field)) for field in extra_fields})
    return result
