"""Role-aware validation helpers for Portuguese invoice NIF fields."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

from PIL import Image


NIF_SYSTEM_PROMPT = (
    "És um especialista em faturas portuguesas. Distingue sempre o vendedor/emissor "
    "do comprador/cliente usando os rótulos, a entidade associada e a posição no "
    "documento. Responde apenas com JSON válido e não inventes valores."
)

NIF_ROLES_PROMPT = (
    "Identifica separadamente os NIFs desta fatura. nif_seller é o NIF/NIPC da "
    "empresa que emitiu a fatura, normalmente junto ao nome e morada do "
    "estabelecimento. nif_buyer é o NIF do cliente/adquirente, normalmente num "
    "bloco Cliente, Nome, Morada ou Adquirente. Devolve exatamente: "
    '{"nif_seller":"","seller_evidence":"","nif_buyer":"",'
    '"buyer_evidence":""}. Em evidence copia o rótulo ou entidade que justifica '
    "a associação. Usa string vazia se o papel não estiver visível."
)

NIF_SELLER_PROMPT = (
    "Extrai apenas o NIF/NIPC do vendedor ou emissor da fatura nesta região. "
    "Procura o número associado à empresa, estabelecimento, cabeçalho, NIF, NIPC "
    'ou N. Contribuinte. Ignora NIFs de Cliente/Adquirente. Devolve exatamente '
    '{"nif_seller":"","seller_evidence":""}.'
)

NIF_BUYER_PROMPT = (
    "Extrai apenas o NIF do comprador, cliente ou adquirente nesta região. Procura "
    "o número associado a Cliente, Adquirente, Nome, Morada, Código postal ou ao "
    "bloco de identificação do cliente. Se o campo NIF disser Consumidor Final e "
    "não houver outro NIF de comprador explícito, devolve nif_buyer vazio e "
    "buyer_evidence igual a Consumidor Final. Se houver um NIF de comprador "
    "impresso noutro local, conserva-o. Ignora o NIF da empresa emissora. Devolve "
    'exatamente {"nif_buyer":"","buyer_evidence":""}.'
)


@dataclass(frozen=True)
class NifCandidate:
    role: str
    crop: str
    raw_output: str
    value: str
    normalized: str | None
    evidence: str


# The first digits the tax authority (AT) assigns, which a misread number
# often lacks (a checksum alone passes one random string in eleven):
#   1, 2, 3          individuals (3 since the 2s ran out)
#   45               non-resident individuals
#   5                companies (pessoas coletivas)
#   6                the state and public bodies
#   70, 74, 75       undivided estates (heranças indivisas)
#   71               non-resident companies
#   72               investment funds
#   77               numbers assigned ex officio
#   78               non-residents in the VAT refund scheme (assigned ex officio)
#   79               exceptional regime (Expo 98)
#   8                sole traders (empresário em nome individual; no longer assigned)
#   90, 91           condominiums, irregular companies, undivided estates
#   98               non-residents without a permanent establishment
#   99               civil companies without legal personality
# 4, 7 and 9 are valid only in the two-digit prefixes listed.
NIF_FIRST_DIGITS = frozenset("123568")
NIF_PREFIXES = frozenset(("45", "70", "71", "72", "74", "75", "77", "78", "79", "90", "91", "98", "99"))
# The number a till prints for "Consumidor Final": checksum-valid, but nobody's.
GENERIC_CONSUMER_NIF = "999999990"


def nif_checksum_ok(digits: str) -> bool:
    weighted_sum = sum(int(digit) * weight for digit, weight in zip(digits[:8], range(9, 1, -1)))
    check_digit = 11 - weighted_sum % 11
    if check_digit >= 10:
        check_digit = 0
    return int(digits[-1]) == check_digit


def normalize_nif(value: object) -> str | None:
    """Nine digits with a valid first digit and checksum; None otherwise.

    999999990, the generic final-consumer number, is not a taxpayer's NIF and
    is rejected (``is_consumer_final_buyer`` recognises it).
    """

    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) != 9 or len(set(digits)) == 1 or digits == GENERIC_CONSUMER_NIF:
        return None
    if digits[0] not in NIF_FIRST_DIGITS and digits[:2] not in NIF_PREFIXES:
        return None
    return digits if nif_checksum_ok(digits) else None


def nif_digits(value: object) -> str | None:
    """Return a plausible nine-digit reading without asserting its checksum."""

    digits = re.sub(r"\D", "", str(value or ""))
    return digits if len(digits) == 9 and len(set(digits)) > 1 else None


def is_consumer_final_evidence(value: object) -> bool:
    """Return true only for explicit Portuguese final-consumer evidence."""

    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())
    return re.search(r"\bcons(?:umidor)? final\b", text) is not None


def is_consumer_final_buyer(value: object) -> bool:
    """A buyer field that names no buyer: 999999990, or "Consumidor Final" without a number."""

    text = str(value or "")
    digits = re.sub(r"\D", "", text)
    if digits == GENERIC_CONSUMER_NIF:
        return True
    return not digits and is_consumer_final_evidence(text)


def consumer_final_agreement(candidates: Iterable[NifCandidate]) -> int:
    """Count buyer crops that explicitly report ``Consumidor Final``."""

    return sum(
        1
        for candidate in candidates
        if candidate.role == "buyer"
        and candidate.normalized is None
        and is_consumer_final_evidence(candidate.evidence)
    )


def resolve_nif_value(value: object, evidence: object) -> tuple[str, str | None]:
    """Use evidence as a recovery source when the model swaps JSON properties."""

    text = " ".join(str(value or "").strip().split())
    normalized = normalize_nif(text)
    if normalized:
        return text, normalized
    evidence_text = " ".join(str(evidence or "").strip().split())
    evidence_nif = normalize_nif(evidence_text)
    if evidence_nif:
        return evidence_text, evidence_nif
    # Preserve an imperfect nine-digit OCR reading for conservative
    # cross-crop reconstruction. It is not treated as a valid NIF here.
    if not nif_digits(text) and nif_digits(evidence_text):
        return evidence_text, None
    return text, None


def nif_fallback_reasons(seller: object, buyer: object) -> list[str]:
    seller_text = str(seller or "").strip()
    # "Consumidor Final" (or 999999990) is no buyer: nothing to re-read.
    buyer_text = "" if is_consumer_final_buyer(buyer) else str(buyer or "").strip()
    normalized_seller = normalize_nif(seller_text)
    normalized_buyer = normalize_nif(buyer_text)
    reasons: list[str] = []
    if not seller_text:
        reasons.append("missing_seller")
        if normalized_buyer:
            reasons.append("possible_role_swap")
    elif normalized_seller is None:
        reasons.append("invalid_seller")
    if buyer_text and normalized_buyer is None:
        reasons.append("invalid_buyer")
    if normalized_seller and normalized_buyer and normalized_seller == normalized_buyer:
        reasons.append("duplicate_nif")
    return reasons


def nif_crops(image: Image.Image) -> dict[str, Image.Image]:
    width, height = image.size

    def crop(top: float, bottom: float) -> Image.Image:
        return image.crop((0, round(height * top), width, round(height * bottom)))

    return {
        "full": image,  # the image itself: a re-read of it reuses its encoding
        "header": crop(0.0, 0.45),
        "upper": crop(0.0, 0.65),
        "customer": crop(0.45, 0.90),
        "buyer_detail": crop(0.52, 0.80),
        "lower": crop(0.35, 1.0),
    }


def nif_prompt_messages(role: str | None = None) -> list[dict[str, Any]]:
    prompt = NIF_ROLES_PROMPT
    if role == "seller":
        prompt = NIF_SELLER_PROMPT
    elif role == "buyer":
        prompt = NIF_BUYER_PROMPT
    return [
        {"role": "system", "content": [{"type": "text", "text": NIF_SYSTEM_PROMPT}]},
        {
            "role": "user",
            "content": [{"type": "image"}, {"type": "text", "text": prompt}],
        },
    ]


def parse_nif_output(text: str) -> dict[str, str]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return {}
    if not isinstance(value, dict):
        return {}
    return {key: " ".join(str(item or "").strip().split()) for key, item in value.items()}


def select_nif_candidate(
    candidates: Iterable[NifCandidate], min_agreement: int = 2
) -> tuple[str | None, int]:
    valid = [candidate.normalized for candidate in candidates if candidate.normalized]
    if not valid:
        return None, 0
    value, agreement = Counter(valid).most_common(1)[0]
    return (value if agreement >= min_agreement else None), agreement


def select_single_valid_candidate(
    candidates: Iterable[NifCandidate], exclude: str = ""
) -> str | None:
    """Return the only checksum-valid reading, ignoring ``exclude``.

    Used only when the model's first reading was invalid: a misread digit
    string passes the checksum about once in eleven, so one valid reading
    among the re-reads is far more likely right than the invalid original.
    Two different valid readings are a conflict and return None.
    """

    valid = {
        candidate.normalized
        for candidate in candidates
        if candidate.normalized and candidate.normalized != exclude
    }
    return valid.pop() if len(valid) == 1 else None


def reconstruct_nif_from_noisy_candidates(
    candidates: Iterable[NifCandidate], min_agreement: int = 2
) -> tuple[str | None, int]:
    """Resolve one OCR-ambiguous digit when the remaining eight agree.

    This is deliberately narrow: at least ``min_agreement`` nine-digit readings
    must agree on eight positions, exactly one position may remain ambiguous,
    and the Portuguese checksum must yield one unique completion.
    """

    readings = [digits for item in candidates if (digits := nif_digits(item.value))]
    if len(readings) < min_agreement:
        return None, 0

    consensus: list[str | None] = []
    support: list[int] = []
    for position in range(9):
        counts = Counter(reading[position] for reading in readings)
        digit, agreement = counts.most_common(1)[0]
        consensus.append(digit if agreement >= min_agreement else None)
        support.append(agreement)

    ambiguous = [index for index, digit in enumerate(consensus) if digit is None]
    if not ambiguous:
        provisional = "".join(str(value) for value in consensus)
        weakest = min(support)
        weak_positions = [
            index for index, agreement in enumerate(support) if agreement == weakest
        ]
        if (
            normalize_nif(provisional) is None
            and len(weak_positions) == 1
            and weakest < len(readings)
            and all(
                agreement == len(readings)
                for index, agreement in enumerate(support)
                if index != weak_positions[0]
            )
        ):
            ambiguous = weak_positions
            consensus[weak_positions[0]] = None
    if len(ambiguous) != 1:
        return None, 0

    position = ambiguous[0]
    valid_completions: list[str] = []
    for digit in "0123456789":
        trial = "".join(digit if index == position else str(value) for index, value in enumerate(consensus))
        if normalize_nif(trial):
            valid_completions.append(trial)

    if len(valid_completions) != 1:
        return None, 0
    return valid_completions[0], min(support[index] for index in range(9) if index != position)
