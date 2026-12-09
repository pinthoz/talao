"""Dataset, prompt and collation helpers for Qwen3-VL invoice extraction."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

import torch
from PIL import Image
from torch.utils.data import Dataset

from invoice_augmentation import InvoiceAugmenter
from invoice_iva_fallback import iva_prompt_messages
from invoice_items import items_messages
from invoice_preprocessing import focus_receipt

# Keys of one purchased line in the items answer, as the items prompt asks.
ITEM_KEYS = ("descricao", "secao", "quantidade", "valor")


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

TRAINING_TASKS = {
    "invoice",
    "invoice_iva_rows",
    "iva_total",
    "iva_rows",
    "seller",
    "seller_header",
    "nif_roles",
    "company",
    "document",
    "priority",
    "date",
    "address",
    "items",
}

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

PRIORITY_SYSTEM_PROMPT = (
    "És um sistema de extração dos campos prioritários de faturas portuguesas. Responde "
    "exclusivamente com JSON válido, sem explicações, e não inventes valores."
)

PRIORITY_USER_PROMPT = (
    "Extrai company, nif_seller, nif_buyer, invoice_number, date, total e iva_amount, por "
    "esta ordem. company é a marca comercial principal completa; nif_seller é o NIF/NIPC "
    "do emissor. Normaliza date para YYYY-MM-DD e os valores monetários para vírgula com "
    "duas casas decimais. Não extraias address."
)

TOTAL_SYSTEM_PROMPT = (
    "És um sistema especializado em identificar o valor total efetivamente cobrado "
    "numa fatura ou recibo. Responde exclusivamente com um objeto JSON válido com "
    "a chave total. Não inventes valores."
)

TOTAL_USER_PROMPT = (
    "Extrai apenas o montante final pago ou a pagar: {\"total\":\"...\"}. "
    "Pode aparecer como Total, Total a pagar, Valor, Montante ou, em recibos de "
    "portagem, Taxa. Não uses IVA, subtotal, troco, saldo, capital social, números "
    "de cartão ou identificadores. Devolve o valor com vírgula e duas casas decimais. "
    "Se o valor não estiver visível nesta imagem, devolve {\"total\":\"\"}."
)

IVA_TOTAL_SYSTEM_PROMPT = (
    "És um sistema especializado em identificar o montante total de IVA explicitamente "
    "impresso numa fatura portuguesa. Responde apenas com JSON válido e não inventes."
)

IVA_TOTAL_USER_PROMPT = (
    "Extrai apenas o IVA total do documento: {\"iva_amount\":\"...\"}. Quando a tabela "
    "tiver várias taxas, soma as parcelas da coluna IVA. Não uses taxa, base tributável, "
    "total com IVA ou total da fatura. Devolve vírgula e duas casas decimais. Se nenhum "
    "montante de IVA estiver explicitamente visível, devolve {\"iva_amount\":\"\"}."
)

SELLER_SYSTEM_PROMPT = (
    "És um sistema especializado em identificar o emissor de uma fatura portuguesa. "
    "Responde exclusivamente com JSON válido e não inventes valores."
)

SELLER_USER_PROMPT = (
    "Extrai apenas company e nif_seller. company é a marca comercial principal "
    "completa, ou a entidade legal quando não existir marca; não uses filial, cidade ou "
    "centro comercial. nif_seller é o NIF/NIPC do emissor. "
    "Se um campo não estiver visível, usa uma string vazia."
)

COMPANY_SYSTEM_PROMPT = (
    "És um sistema especializado em identificar o nome da empresa vendedora numa "
    "fatura. Responde exclusivamente com JSON válido e não inventes valores."
)

COMPANY_USER_PROMPT = (
    "Extrai apenas company: a marca comercial principal completa que identifica o "
    "vendedor. Quando não existir marca, usa a entidade legal impressa. Não uses "
    "morada, localidade, filial, centro comercial, nome do cliente, slogan, NIF ou "
    "texto legal. Responde exatamente no formato {\"company\":\"...\"}; se não "
    "estiver visível, usa uma string vazia."
)

DOCUMENT_SYSTEM_PROMPT = (
    "És um sistema especializado em identificar uma fatura e o respetivo comprador. "
    "Responde exclusivamente com JSON válido e não inventes valores."
)

DOCUMENT_USER_PROMPT = (
    "Extrai apenas date, invoice_number e nif_buyer. Normaliza date para YYYY-MM-DD. "
    "invoice_number é o identificador da fatura/recibo e não é ATCUD, certificado, "
    "transação, terminal ou caixa. nif_buyer é o NIF do cliente/adquirente, não o do "
    "vendedor. Se um campo não estiver visível, usa uma string vazia."
)

DATE_SYSTEM_PROMPT = (
    "És um sistema de leitura de datas em faturas portuguesas. Responde apenas com "
    "JSON válido. Copia a data de emissão visível no documento e normaliza-a para "
    "YYYY-MM-DD; não a deduzas do número da fatura, de datas de validade, do ATCUD "
    "ou do dia atual. Se não estiver legível, devolve uma string vazia."
)

DATE_USER_PROMPT = 'Extrai apenas a data de emissão: {"date":"YYYY-MM-DD"}.'

ADDRESS_SYSTEM_PROMPT = (
    "És um sistema de leitura de moradas em faturas portuguesas. Responde apenas "
    "com JSON válido. Extrai só a morada do vendedor impressa junto ao nome ou NIF "
    "do emissor. Não uses a morada do comprador. Não completes rua, código postal "
    "ou localidade a partir da empresa, de outras faturas ou de conhecimento prévio. "
    "Se a morada do vendedor não estiver legível, devolve uma string vazia."
)

ADDRESS_USER_PROMPT = 'Extrai apenas a morada do vendedor: {"address":"..."}.'

NIF_ROLES_SYSTEM_PROMPT = (
    "És um sistema especializado em distinguir os intervenientes numa fatura "
    "portuguesa. Responde exclusivamente com JSON válido e não inventes valores."
)

NIF_ROLES_USER_PROMPT = (
    "Extrai apenas nif_seller e nif_buyer. nif_seller é o NIF/NIPC do emissor, "
    "normalmente junto ao nome e morada no cabeçalho. nif_buyer é o NIF do cliente "
    "ou adquirente, normalmente num bloco Cliente, Adquirente, Nome ou Morada. Não "
    "troques os dois números. Quando o campo NIF do comprador disser Consumidor "
    "Final e não houver outro NIF de comprador explícito, devolve nif_buyer vazio. "
    "Se existir um NIF do comprador impresso noutro local, conserva-o. "
    "Se um valor não estiver visível, usa uma string vazia."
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


def target_json(target: dict[str, Any]) -> str:
    return json.dumps(canonical_target(target), ensure_ascii=False, separators=(",", ":"))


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


def total_prompt_messages() -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": [{"type": "text", "text": TOTAL_SYSTEM_PROMPT}]},
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": TOTAL_USER_PROMPT},
            ],
        },
    ]


def iva_total_prompt_messages() -> list[dict[str, Any]]:
    return [
        {
            "role": "system",
            "content": [{"type": "text", "text": IVA_TOTAL_SYSTEM_PROMPT}],
        },
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": IVA_TOTAL_USER_PROMPT},
            ],
        },
    ]


def focused_prompt_messages(system_prompt: str, user_prompt: str) -> list[dict[str, Any]]:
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


def seller_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(SELLER_SYSTEM_PROMPT, SELLER_USER_PROMPT)


def company_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(COMPANY_SYSTEM_PROMPT, COMPANY_USER_PROMPT)


def nif_roles_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(NIF_ROLES_SYSTEM_PROMPT, NIF_ROLES_USER_PROMPT)


def document_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(DOCUMENT_SYSTEM_PROMPT, DOCUMENT_USER_PROMPT)


def date_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(DATE_SYSTEM_PROMPT, DATE_USER_PROMPT)


def address_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(ADDRESS_SYSTEM_PROMPT, ADDRESS_USER_PROMPT)


def priority_prompt_messages() -> list[dict[str, Any]]:
    return focused_prompt_messages(PRIORITY_SYSTEM_PROMPT, PRIORITY_USER_PROMPT)


def training_messages(
    target: dict[str, Any],
    task: str = "invoice",
    iva_rows: list[dict[str, str]] | None = None,
    items: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    if task == "items":
        if not items:
            raise ValueError("The items task needs a non-empty list of lines")
        messages = items_messages()
        answer = json.dumps(
            {"items": [{key: str(item.get(key, "")) for key in ITEM_KEYS} for item in items]},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "invoice":
        messages = prompt_messages("v3")
        canonical = canonical_target(target)
        answer = json.dumps(
            {
                field: canonical[field]
                for field in (
                    "company",
                    "nif_seller",
                    "nif_buyer",
                    "invoice_number",
                    "date",
                    "total",
                    "iva_amount",
                    "address",
                )
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "invoice_iva_rows":
        messages = prompt_messages("v3", include_iva_rows=True)
        canonical = canonical_target(target)
        answer = json.dumps(
            {
                "company": canonical["company"],
                "nif_seller": canonical["nif_seller"],
                "nif_buyer": canonical["nif_buyer"],
                "invoice_number": canonical["invoice_number"],
                "date": canonical["date"],
                "total": canonical["total"],
                "iva_amount": canonical["iva_amount"],
                "iva_rows": iva_rows or [],
                "address": canonical["address"],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "iva_total":
        messages = iva_total_prompt_messages()
        answer = json.dumps(
            {"iva_amount": canonical_target(target)["iva_amount"]},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "iva_rows":
        messages = iva_prompt_messages()
        answer = json.dumps(
            {"iva_rows": iva_rows or []}, ensure_ascii=False, separators=(",", ":")
        )
    elif task in {"seller", "seller_header"}:
        messages = seller_prompt_messages()
        canonical = canonical_target(target)
        answer = json.dumps(
            {field: canonical[field] for field in ("company", "nif_seller")},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "nif_roles":
        messages = nif_roles_prompt_messages()
        canonical = canonical_target(target)
        answer = json.dumps(
            {
                field: canonical[field]
                for field in ("nif_seller", "nif_buyer")
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "company":
        messages = company_prompt_messages()
        answer = json.dumps(
            {"company": canonical_target(target)["company"]},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "document":
        messages = document_prompt_messages()
        canonical = canonical_target(target)
        answer = json.dumps(
            {field: canonical[field] for field in ("date", "invoice_number", "nif_buyer")},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task in {"date", "address"}:
        messages = date_prompt_messages() if task == "date" else address_prompt_messages()
        answer = json.dumps(
            {task: canonical_target(target)[task]},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    elif task == "priority":
        messages = priority_prompt_messages()
        canonical = canonical_target(target)
        answer = json.dumps(
            {
                field: canonical[field]
                for field in (
                    "company",
                    "nif_seller",
                    "nif_buyer",
                    "invoice_number",
                    "date",
                    "total",
                    "iva_amount",
                )
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    else:
        raise ValueError(f"Unknown training task: {task}")
    return messages + [
        {"role": "assistant", "content": [{"type": "text", "text": answer}]}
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


def load_metadata(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        row = json.loads(line)
        try:
            target = json.loads(row["ground_truth"])["gt_parse"]
            image_path = (path.parent / row["file_name"]).resolve()
            sample_id = row["sample_id"]
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid metadata at {path}:{line_number}") from exc
        if not image_path.is_file():
            raise FileNotFoundError(image_path)
        iva_rows = row.get("iva_rows")
        if iva_rows is not None and not isinstance(iva_rows, list):
            raise ValueError(f"Invalid iva_rows at {path}:{line_number}")
        extra_tasks = row.get("extra_tasks", [])
        if not isinstance(extra_tasks, list) or any(
            task not in TRAINING_TASKS - {"invoice"} for task in extra_tasks
        ):
            raise ValueError(f"Invalid extra_tasks at {path}:{line_number}")
        if any(
            task in {"invoice_iva_rows", "iva_rows"} for task in extra_tasks
        ) and iva_rows is None:
            raise ValueError(f"extra_tasks de IVA sem iva_rows em {path}:{line_number}")
        items_target = row.get("items_target")
        if ("items" in extra_tasks) != bool(items_target) or (
            items_target is not None and (
                not isinstance(items_target, list)
                or not all(isinstance(item, dict) and set(item) == set(ITEM_KEYS) for item in items_target)
            )
        ):
            raise ValueError(f"items task and items_target disagree at {path}:{line_number}")
        rows.append(
            {
                "sample_id": sample_id,
                "image_path": image_path,
                "target": target,
                "iva_rows": iva_rows,
                "extra_tasks": list(extra_tasks),
                "items_target": items_target,
            }
        )
    return rows


class QwenInvoiceDataset(Dataset):
    def __init__(
        self,
        metadata_path: Path,
        training: bool,
        limit: int | None = None,
        seed: int = 42,
        augmentation: str = "none",
        augmentation_probability: float = 0.0,
        iva_multitask: bool = False,
        iva_total_probability: float = 1.0,
        iva_empty_probability: float = 0.25,
        iva_rows_repeats: int = 1,
        invoice_iva_rows_repeats: int = 0,
        seller_task_probability: float = 0.0,
        company_task_probability: float = 0.0,
        seller_header_task_probability: float = 0.0,
        seller_header_crop_ratio: float = 0.60,
        nif_roles_task_probability: float = 0.0,
        document_task_probability: float = 0.0,
        date_task_probability: float = 0.0,
        address_task_probability: float = 0.0,
        priority_task_probability: float = 0.0,
        image_focus_probability: float = 0.0,
    ) -> None:
        rows = load_metadata(metadata_path)
        if limit is not None:
            rng = random.Random(seed)
            rng.shuffle(rows)
            rows = rows[:limit]
        if not 0.0 <= iva_empty_probability <= 1.0:
            raise ValueError("iva_empty_probability must be between 0 and 1")
        if not 0.0 <= iva_total_probability <= 1.0:
            raise ValueError("iva_total_probability must be between 0 and 1")
        if not 0.0 <= seller_task_probability <= 1.0:
            raise ValueError("seller_task_probability must be between 0 and 1")
        if not 0.0 <= company_task_probability <= 1.0:
            raise ValueError("company_task_probability must be between 0 and 1")
        if not 0.0 <= seller_header_task_probability <= 1.0:
            raise ValueError("seller_header_task_probability must be between 0 and 1")
        if not 0.30 <= seller_header_crop_ratio <= 0.80:
            raise ValueError("seller_header_crop_ratio must be between 0.30 and 0.80")
        if not 0.0 <= nif_roles_task_probability <= 1.0:
            raise ValueError("nif_roles_task_probability must be between 0 and 1")
        if not 0.0 <= document_task_probability <= 1.0:
            raise ValueError("document_task_probability must be between 0 and 1")
        if not 0.0 <= date_task_probability <= 1.0:
            raise ValueError("date_task_probability must be between 0 and 1")
        if not 0.0 <= address_task_probability <= 1.0:
            raise ValueError("address_task_probability must be between 0 and 1")
        if not 0.0 <= priority_task_probability <= 1.0:
            raise ValueError("priority_task_probability must be between 0 and 1")
        if not 0.0 <= image_focus_probability <= 1.0:
            raise ValueError("image_focus_probability must be between 0 and 1")
        if iva_rows_repeats < 1:
            raise ValueError("iva_rows_repeats must be at least 1")
        if invoice_iva_rows_repeats < 0:
            raise ValueError("invoice_iva_rows_repeats cannot be negative")
        expanded_rows: list[dict[str, Any]] = []
        task_rng = random.Random(seed + (0 if training else 1))
        for row in rows:
            expanded_rows.append(row | {"task": "invoice"})
            if not training:
                continue
            expanded_rows.extend(
                row | {"task": task} for task in row["extra_tasks"]
            )
            if task_rng.random() < priority_task_probability:
                expanded_rows.append(row | {"task": "priority"})
            if task_rng.random() < seller_task_probability:
                expanded_rows.append(row | {"task": "seller"})
            if row["target"].get("company") and task_rng.random() < company_task_probability:
                expanded_rows.append(row | {"task": "company"})
            if (
                (row["target"].get("company") or row["target"].get("nif_seller"))
                and task_rng.random() < seller_header_task_probability
            ):
                expanded_rows.append(row | {"task": "seller_header"})
            if (
                (row["target"].get("nif_seller") or row["target"].get("nif_buyer"))
                and task_rng.random() < nif_roles_task_probability
            ):
                expanded_rows.append(row | {"task": "nif_roles"})
            if task_rng.random() < document_task_probability:
                expanded_rows.append(row | {"task": "document"})
            if task_rng.random() < date_task_probability:
                expanded_rows.append(row | {"task": "date"})
            if task_rng.random() < address_task_probability:
                expanded_rows.append(row | {"task": "address"})
            if not iva_multitask:
                continue
            if row["iva_rows"] is not None:
                expanded_rows.extend(
                    row | {"task": "invoice_iva_rows"}
                    for _ in range(invoice_iva_rows_repeats)
                )
                expanded_rows.extend(
                    row | {"task": "iva_rows"} for _ in range(iva_rows_repeats)
                )
            elif row["target"].get("iva_amount"):
                if task_rng.random() < iva_total_probability:
                    expanded_rows.append(row | {"task": "iva_total"})
            elif task_rng.random() < iva_empty_probability:
                expanded_rows.append(row | {"task": "iva_total"})
        self.rows = expanded_rows
        self.training = training
        self.image_focus_probability = (
            image_focus_probability if training else 0.0
        )
        self.seller_header_crop_ratio = seller_header_crop_ratio
        self.augmenter = (
            InvoiceAugmenter(augmentation, augmentation_probability)
            if training and augmentation != "none" and augmentation_probability > 0
            else None
        )

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> dict[str, Any]:
        row = self.rows[index]
        with Image.open(row["image_path"]) as handle:
            image = handle.convert("RGB")
            if row["task"] == "items":
                # Inference reads the lines from the receipt-focused image,
                # and the item targets were read from that image too.
                image, _ = focus_receipt(image)
            elif (
                self.image_focus_probability > 0
                and random.random() < self.image_focus_probability
            ):
                image, _ = focus_receipt(image)
            if self.augmenter is not None:
                image = self.augmenter(image)
            if row["task"] == "seller_header":
                width, height = image.size
                image = image.crop(
                    (0, 0, width, max(1, int(height * self.seller_header_crop_ratio)))
                )
        return {
            "sample_id": row["sample_id"],
            "image": image,
            "target": row["target"],
            "task": row["task"],
            "iva_rows": row["iva_rows"],
            "items": row.get("items_target"),
        }


class QwenInvoiceCollator:
    def __init__(self, processor: Any, max_length: int = 768) -> None:
        self.processor = processor
        self.max_length = max_length

    def __call__(self, examples: list[dict[str, Any]]) -> dict[str, torch.Tensor]:
        images = [example["image"] for example in examples]
        task_prompts = {
            "invoice": prompt_messages,
            "invoice_iva_rows": lambda: prompt_messages(
                "v3", include_iva_rows=True
            ),
            "iva_total": iva_total_prompt_messages,
            "iva_rows": iva_prompt_messages,
            "seller": seller_prompt_messages,
            "seller_header": seller_prompt_messages,
            "nif_roles": nif_roles_prompt_messages,
            "company": company_prompt_messages,
            "document": document_prompt_messages,
            "date": date_prompt_messages,
            "address": address_prompt_messages,
            "priority": priority_prompt_messages,
            "items": items_messages,
        }
        prompt_texts = [
            self.processor.apply_chat_template(
                task_prompts[example["task"]](),
                tokenize=False,
                add_generation_prompt=True,
            )
            for example in examples
        ]
        full_texts = [
            self.processor.apply_chat_template(
                training_messages(
                    example["target"], example["task"], example["iva_rows"], example.get("items")
                ),
                tokenize=False,
                add_generation_prompt=False,
            )
            for example in examples
        ]
        common = {
            "images": images,
            "padding": True,
            "return_tensors": "pt",
        }
        prompt_batch = self.processor(text=prompt_texts, **common)
        batch = self.processor(text=full_texts, **common)
        prompt_lengths = prompt_batch["attention_mask"].sum(dim=1).tolist()
        full_lengths = batch["attention_mask"].sum(dim=1).tolist()
        longest = max(int(length) for length in full_lengths)
        if longest > self.max_length:
            raise ValueError(
                f"Multimodal sequence with {longest} tokens exceeds max_length="
                f"{self.max_length}; increase --max-length. The example will not be truncated."
            )
        labels = batch["input_ids"].clone()
        labels[batch["attention_mask"] == 0] = -100
        for row_index, prompt_length in enumerate(prompt_lengths):
            labels[row_index, : int(prompt_length)] = -100
        if not torch.any(labels != -100):
            raise ValueError("O max_length removeu toda a resposta supervisionada")
        batch["labels"] = labels
        return dict(batch)
