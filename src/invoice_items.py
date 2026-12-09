"""Line items of a receipt and a spending category for each one.

Two extra model calls, separate from the field extraction:

1. ``items_messages``: the receipt image, asking for every purchased line as
   printed (description, quantity, line value). The description is what
   matters; quantity and value are kept when the model reads them.
2. ``category_messages``: text only, the item descriptions and the seller,
   asking for one category per item from ``CATEGORIES``.

The receipt category is the category with the largest share of the line
values (or of the items, when values are missing).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from decimal import Decimal
from typing import Any, Iterable, Mapping

from invoice_amounts import format_amount, parse_amount  # noqa: F401 (re-exported)

CATEGORIES = (
    "alimentação",
    "restauração",
    "transportes",
    "saúde",
    "higiene e beleza",
    "casa",
    "animais",
    "eletrónica",
    "vestuário",
    "lazer",
    "serviços",
    "compras gerais",
)
FALLBACK_CATEGORY = "compras gerais"

ITEMS_SYSTEM_PROMPT = (
    "És um sistema de leitura de faturas e talões portugueses. "
    "Respondes apenas com JSON válido."
)
ITEMS_USER_PROMPT = (
    "Lista todos os artigos comprados neste talão, pela ordem em que aparecem. "
    'Responde só com JSON: {"items":[{"descricao":"...","secao":"...","quantidade":"...","valor":"..."}]}.\n'
    "- descricao: o nome do artigo exatamente como está impresso, sem a letra da taxa de IVA "
    "entre parênteses e sem a quantidade no início.\n"
    "- secao: o título de secção impresso acima do artigo (por exemplo \"Padaria\" ou "
    "\"Frutas e Legumes\"), ou \"\" se o talão não tiver secções. Os títulos de secção não são artigos.\n"
    "- Não incluas linhas de poupança, desconto, \"acumula em cartão\", subtotal, total, "
    "pagamento, troco ou IVA.\n"
    "- quantidade: unidades ou peso quando aparecem (\"2 X 1,29\" dá \"2\"); senão \"1\".\n"
    "- valor: o valor da linha na coluna da direita, não a poupança nem o desconto."
)

CATEGORY_SYSTEM_PROMPT = "Classificas despesas. Respondes apenas com JSON válido."


def items_messages() -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": [{"type": "text", "text": ITEMS_SYSTEM_PROMPT}]},
        {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": ITEMS_USER_PROMPT}]},
    ]


def category_messages(
    descriptions: list[str], company: str = "", sections: list[str] | None = None
) -> list[dict[str, Any]]:
    sections = sections or [""] * len(descriptions)
    numbered = "\n".join(
        f"{index}. {text}" + (f" (secção: {section})" if section else "")
        for index, (text, section) in enumerate(zip(descriptions, sections), 1)
    )
    seller = f"Loja ou vendedor: {company}\n" if company else ""
    prompt = (
        f"{seller}Artigos de um talão (abreviados como na impressão):\n{numbered}\n\n"
        f"Dá uma categoria a cada artigo, escolhida desta lista: {', '.join(CATEGORIES)}.\n"
        "Comida e bebidas compradas numa loja ou supermercado (fruta, legumes, pão, mercearia) são "
        "\"alimentação\"; pratos, petiscos, sobremesas, cafés e bebidas servidos num restaurante, "
        "café ou bar são \"restauração\". Comida para animais é \"animais\"; combustível e portagens "
        "são \"transportes\"; sacos e artigos de cozinha ou limpeza são \"casa\". A secção do "
        "talão, quando existe, é a melhor pista.\n"
        f'Responde só com JSON: {{"categorias":["...", ...]}}, com {len(descriptions)} '
        "categorias pela mesma ordem."
    )
    return [
        {"role": "system", "content": [{"type": "text", "text": CATEGORY_SYSTEM_PROMPT}]},
        {"role": "user", "content": [{"type": "text", "text": prompt}]},
    ]


def _json_object(text: str) -> Any:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        return json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None


_LEADING_TAX_CODE = re.compile(r"^\(\s*[A-Z0-9]{1,2}\s*\)\s*", re.I)
_SECTION_HEADER = re.compile(r":\s*$")
# Receipt lines the model sometimes appends to a description or lists as items.
_NOISE = r"(?:poupan[cç]a|acumula em cart[aã]o|desconto(?: direto| cart[aã]o(?: utilizado)?)?)"
_TRAILING_NOISE = re.compile(rf"(?:\s+(?:{_NOISE}|\d+(?:[.,]\d+)?\s*x\s*\d+[.,]\d+))+\s*$", re.I)
_ONLY_NOISE = re.compile(rf"^(?:{_NOISE}|sub-?total|total(?: a pagar)?|troco|iva)\b.*$", re.I)
# The model occasionally switches to Cyrillic mid-word ("marмелада").
_CYRILLIC = dict(zip(
    "абвгдеёзийклмнопрстуфхцыэАБВГДЕЁЗИЙКЛМНОПРСТУФХЦЫЭ",
    "abvgdeeziiklmnoprstufhcyeABVGDEEZIIKLMNOPRSTUFHCYE",
))


def clean_description(text: str) -> str:
    """Strip tax codes, appended savings lines and ``2 X 1,29`` from a description."""

    text = "".join(_CYRILLIC.get(char, char) for char in " ".join(str(text or "").split()))
    text = _LEADING_TAX_CODE.sub("", text)
    return _TRAILING_NOISE.sub("", text).strip()


def _truncated_items_object(text: str) -> Any:
    """The complete lines of an items answer cut off mid-way (the token budget ran out).

    ``{"items":[{...},{...},{"descr`` -> ``{"items":[{...},{...}]}``: closed
    after the last complete line, trying the last few ``}`` from the end.
    """

    start = text.find("{")
    if start < 0 or '"items"' not in text:
        return None
    ends = [index for index, char in enumerate(text) if char == "}" and index > start]
    for end in reversed(ends[-8:]):
        try:
            value = json.loads(text[start : end + 1] + "]}")
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("items"), list):
            return value
    return None


def items_token_budget(size: tuple[int, int], base: int = 1536, ceiling: int = 3584) -> int:
    """The items answer's max_new_tokens for an upright receipt of this (width, height).

    1536 tokens hold about 43 lines; a long receipt photographed whole is a
    tall strip, so the budget grows with height / width beyond 2.5 (twice at
    5, up to ``ceiling``). It is a cap, not a cost: a short answer stops at
    its end whatever the budget, so only receipts that need it take longer.
    """

    width, height = size
    aspect = height / max(1, width)
    return int(min(ceiling, max(base, round(base * aspect / 2.5 / 64) * 64)))


def parse_items_output(text: str) -> list[dict[str, str]]:
    """Return ``[{"description", "quantity", "amount"}]``; drops section headers and empty lines."""

    value = _json_object(text)
    if value is None:
        value = _truncated_items_object(text)
    rows = value.get("items") if isinstance(value, dict) else None
    if not isinstance(rows, list):
        return []
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        description = clean_description(row.get("descricao") or row.get("description"))
        if not description or _SECTION_HEADER.search(description) or _ONLY_NOISE.match(description):
            continue
        section = " ".join(str(row.get("secao") or row.get("section") or "").split()).rstrip(":").strip()
        items.append({
            "description": description,
            "section": section,
            "quantity": normalize_quantity(row.get("quantidade") or row.get("quantity")),
            "amount": format_amount(parse_amount(row.get("valor") or row.get("amount"))),
        })
    return items


def normalize_quantity(value: Any) -> str:
    """``"2 X 0,65"`` -> ``"2"``; ``"0,278 X 2,19"`` -> ``"0,278"``; otherwise as given."""

    text = " ".join(str(value or "").split())
    match = re.match(r"^(\d+(?:[.,]\d+)?)\s*[xX×]\s*\d", text)
    return match.group(1) if match else text


def items_total_check(items: Iterable[Mapping[str, str]], total: str) -> dict[str, Any]:
    """Compare the sum of the line values with the receipt total.

    A mismatch is a warning, not an error: card savings and coupons printed
    after the lines lower the total legitimately.
    """

    amounts = [parse_amount(item.get("amount")) for item in items]
    known = [amount for amount in amounts if amount is not None]
    receipt_total = parse_amount(total)
    items_sum = sum(known, Decimal("0")) if known else None
    matches = (
        None
        if items_sum is None or receipt_total is None or len(known) != len(amounts)
        else abs(items_sum - receipt_total) <= Decimal("0.01")
    )
    return {
        "items_sum": format_amount(items_sum),
        "total": format_amount(receipt_total),
        "missing_amounts": len(amounts) - len(known),
        "matches_total": matches,
    }


def normalize_category(value: Any) -> str:
    text = " ".join(str(value or "").strip().lower().split())
    if text in CATEGORIES:
        return text
    plain = _strip_accents(text)
    for category in CATEGORIES:
        if plain == _strip_accents(category) or plain.startswith(_strip_accents(category)):
            return category
    return section_category(text) or FALLBACK_CATEGORY


# Words that decide the category on their own, before the model's answer. The
# model reads Portuguese receipt abbreviations ("AL HUM GATO" = wet cat food)
# as groceries, so these keep pet food and fuel out of "alimentação".
CATEGORY_KEYWORDS = {
    # Not "pet" alone: it is also the plastic of water bottles.
    "animais": r"gato|gatos|c[aã]o|c[aã]es|petfood|felix|whiskas|friskies|pedigree|purina|"
               r"gourmet gold|sheba|areia gato|ra[cç][aã]o",
    "transportes": r"gas[oó]leo|gasolina|diesel|adblue|gpl|portagem|portagens|combust[ií]vel",
}
_CATEGORY_PATTERNS = {
    category: re.compile(rf"\b(?:{pattern})\b", re.I) for category, pattern in CATEGORY_KEYWORDS.items()
}
# Supermarket section titles ("Frutas e Legumes:", "Petfood and Care:"). The
# model also tends to answer with them instead of a category from the list.
SECTION_KEYWORDS = {
    "animais": r"petfood|pet food|animais|pet\b",
    "casa": r"casa|cozinha|lavand|limpeza|drogaria|bazar|jardim",
    "higiene e beleza": r"higiene|beleza|perfumaria|cosm[eé]tica|cuidado pessoal",
    "eletrónica": r"eletr[oó]nica|electr[oó]nica|inform[aá]tica|telem[oó]veis",
    "vestuário": r"vestu[aá]rio|t[eê]xtil|roupa|cal[cç]ado",
    "alimentação": r"frutas?|legumes|verduras|padaria|p[aã]o|pastelaria|mercearia|latic[ií]nios|"
                   r"charcutaria|queijos?|talho|carne|peixaria|peixe|congelados|bebidas|"
                   r"soft drinks|vinhos?|pequeno almo[cç]o|take away|frescos|iogurtes|doces|alimenta",
}
_SECTION_PATTERNS = {
    category: re.compile(rf"\b(?:{pattern})", re.I) for category, pattern in SECTION_KEYWORDS.items()
}


# Where the receipt is from. In a restaurant, café or bar the food and drink
# are "restauração", whatever they would be on a supermarket receipt; the
# model categorises each line on its own and calls a Coca-Cola or a focaccia
# groceries. Matched without accents.
FOOD_SERVICE_COMPANY = re.compile(
    r"\b(?:restaurante|rest\.|tasca|tasquinha|taberna|cervejaria|marisqueira|churrasqueira|"
    r"pizzaria|hamburgueria|sushi|snack|snack-bar|bar|cafe|cafetaria|pastelaria|confeitaria|"
    r"gelataria|bistro|bistrot|grill|steakhouse|cantina|refeitorio|tapas|ramen|poke|brunch|"
    r"kitchen|burger|tasty|gourmet|sabores|petiscos)\b",
    re.I,
)
# Shops whose prepared food stays "alimentação" (and fuel stations' shops).
RETAIL_COMPANY = re.compile(
    r"\b(?:continente|pingo doce|lidl|aldi|intermarche|minipreco|auchan|jumbo|mercadona|spar|"
    r"meu super|amanhecer|el corte ingles|supermercados?|hipermercados?|minimercado|mercearia|"
    r"frutaria|talho|farmacia|parafarmacia|worten|fnac|ikea|leroy merlin|decathlon|primark|"
    r"galp|bp|repsol|prio|cepsa)\b",
    re.I,
)
# Lines that only a restaurant, café or bar prints.
FOOD_SERVICE_ITEMS = re.compile(
    r"\b(?:couvert|menu|prato|pratos|dose|meia dose|sobremesa|entrada|cafe refei\w*|bica|galao|"
    r"imperial|caneca|jarro|taxa de servico|gorjeta|nigiri|sashimi|gunkan|uramaki|temaki|"
    r"hossomaki|maki|hot roll|gyoza|bao|ramen|poke|tapas?|petiscos?|francesinha|hamb|burger|"
    r"bitoque|prego|bifana|tosta|omelete|focaccia|bruschetta|risotto|cocktail|mojito|caipirinha|"
    r"sangria|vinho da casa|chef)\b",
    re.I,
)


def food_service_venue(company: str, items: Iterable[Mapping[str, str]]) -> bool:
    """True when the receipt is from a restaurant, café or bar.

    A known shop never is. Otherwise the seller's name decides, or else the
    lines: at least two (and a quarter) already categorised "restauração", or
    at least three (and 30%) that only a restaurant prints.
    """

    seller = _strip_accents(str(company or ""))
    if RETAIL_COMPANY.search(seller):
        return False
    if FOOD_SERVICE_COMPANY.search(seller):
        return True
    lines = list(items)
    if not lines:
        return False
    served = sum(1 for item in lines if item.get("category") == "restauração")
    if served >= 2 and served >= 0.25 * len(lines):
        return True
    printed = sum(1 for item in lines if FOOD_SERVICE_ITEMS.search(_strip_accents(str(item.get("description") or ""))))
    return printed >= 3 and printed >= 0.3 * len(lines)


def apply_food_service(items: list[dict[str, Any]], company: str) -> bool:
    """In a restaurant, café or bar, turn "alimentação" lines into "restauração"."""

    if not food_service_venue(company, items):
        return False
    for item in items:
        if item.get("category") == "alimentação":
            item["category"] = "restauração"
    return True


def keyword_category(description: str) -> str | None:
    for category, pattern in _CATEGORY_PATTERNS.items():
        if pattern.search(description):
            return category
    return None


def section_category(section: str) -> str | None:
    """Category implied by a printed section title, if it is a known one."""

    for category, pattern in _SECTION_PATTERNS.items():
        if section and pattern.search(section):
            return category
    return None


def parse_category_output(text: str, expected: int) -> list[str] | None:
    """Return one category per item, or None when the answer has the wrong length."""

    value = _json_object(text)
    rows = value.get("categorias") or value.get("categories") if isinstance(value, dict) else None
    if not isinstance(rows, list) or len(rows) != expected:
        return None
    return [normalize_category(row) for row in rows]


def receipt_category(items: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    """Main category by line value, with the share of each category."""

    weights: Counter[str] = Counter()
    counts: Counter[str] = Counter()
    all_amounts = True
    for item in items:
        category = item.get("category") or FALLBACK_CATEGORY
        counts[category] += 1
        amount = parse_amount(item.get("amount"))
        if amount is not None and amount > 0:
            weights[category] += float(amount)
        else:
            all_amounts = False
    # Values decide only when every line has one; otherwise count the items.
    basis = "amount" if counts and all_amounts else "count"
    shares = weights if basis == "amount" else counts
    if not shares:
        return {"category": "", "basis": basis, "shares": {}}
    grand = sum(shares.values())
    ordered = sorted(shares.items(), key=lambda pair: (-pair[1], CATEGORIES.index(pair[0])))
    return {
        "category": ordered[0][0],
        "basis": basis,
        "shares": {category: round(value / grand, 3) for category, value in ordered},
    }


def _strip_accents(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char)
    )


def comparable_description(text: str) -> str:
    """Upper case, no accents, single spaces: for matching against labels."""

    return " ".join(_strip_accents(str(text or "")).upper().split())
