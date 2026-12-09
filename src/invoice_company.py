from __future__ import annotations

import json
import re
import threading
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from PIL import Image


DEFAULT_COMPANY_LEXICON = (
    Path(__file__).resolve().parents[1] / "config" / "company_lexicon.json"
)
DEFAULT_COMPANY_ALIASES = (
    Path(__file__).resolve().parents[1] / "config" / "company_aliases.json"
)


def normalize_company_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").strip().casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("&", " e ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


@dataclass(frozen=True)
class CompanyLexicon:
    companies: tuple[str, ...]
    aliases: dict[str, str]


@dataclass(frozen=True)
class CompanyMatch:
    original: str
    normalized: str
    canonical: str
    confidence: float
    reason: str

    @property
    def matched(self) -> bool:
        return bool(self.canonical)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CompanyCandidate:
    crop: str
    value: str
    raw_output: str
    canonical: str
    confidence: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_aliases(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_aliases = payload.get("aliases", {}) if isinstance(payload, dict) else {}
    aliases: dict[str, str] = {}
    if not isinstance(raw_aliases, dict):
        return aliases
    for key, value in raw_aliases.items():
        if isinstance(value, list):
            canonical = str(key or "").strip()
            for alias in value:
                alias_key = normalize_company_text(alias)
                if alias_key and canonical:
                    aliases[alias_key] = canonical
        else:
            alias_key = normalize_company_text(key)
            canonical = str(value or "").strip()
            if alias_key and canonical:
                aliases[alias_key] = canonical
    return aliases


def load_company_lexicon(
    path: str | Path | None = None,
    *,
    aliases_path: str | Path | None = None,
) -> CompanyLexicon:
    lexicon_path = Path(path or DEFAULT_COMPANY_LEXICON)
    if not lexicon_path.exists():
        return CompanyLexicon(companies=(), aliases={})

    payload = json.loads(lexicon_path.read_text(encoding="utf-8"))
    raw_companies = payload.get("companies", []) if isinstance(payload, dict) else []

    companies: list[str] = []
    seen: set[str] = set()
    for value in raw_companies:
        company = str(value or "").strip()
        key = normalize_company_text(company)
        if company and key and key not in seen:
            companies.append(company)
            seen.add(key)

    aliases = _load_aliases(lexicon_path)
    if aliases_path is not None:
        aliases.update(_load_aliases(Path(aliases_path)))

    return CompanyLexicon(companies=tuple(companies), aliases=aliases)


def load_deployment_company_lexicon(
    path: str | Path | None = None,
    *,
    aliases_path: str | Path | None = DEFAULT_COMPANY_ALIASES,
) -> CompanyLexicon:
    """Load the training lexicon plus an explicit production alias overlay."""

    return load_company_lexicon(path, aliases_path=aliases_path)


def _mtime(path: str | Path | None) -> int | None:
    try:
        return Path(path).stat().st_mtime_ns if path is not None else None
    except OSError:
        return None


_LEXICON_CACHE: dict[tuple[Any, ...], CompanyLexicon] = {}
_LEXICON_LOCK = threading.Lock()


def cached_deployment_company_lexicon(
    path: str | Path | None = None,
    *,
    aliases_path: str | Path | None = DEFAULT_COMPANY_ALIASES,
) -> CompanyLexicon:
    """``load_deployment_company_lexicon``, read again only when a file changes.

    Every reading used to parse both JSON files; the key holds the paths and
    their modification times, so an edited file is picked up on the next call.
    """

    lexicon_path = Path(path or DEFAULT_COMPANY_LEXICON)
    key = (str(lexicon_path), _mtime(lexicon_path), str(aliases_path), _mtime(aliases_path))
    with _LEXICON_LOCK:
        cached = _LEXICON_CACHE.get(key)
        if cached is None:
            cached = load_deployment_company_lexicon(lexicon_path, aliases_path=aliases_path)
            _LEXICON_CACHE.clear()
            _LEXICON_CACHE[key] = cached
        return cached


def canonicalize_company(
    value: Any,
    lexicon: CompanyLexicon,
    *,
    fuzzy_threshold: float = 0.88,
    ambiguity_margin: float = 0.04,
) -> CompanyMatch:
    original = str(value or "").strip()
    normalized = normalize_company_text(original)
    if not normalized:
        return CompanyMatch(original, normalized, "", 0.0, "empty")

    alias_match = lexicon.aliases.get(normalized)
    if alias_match:
        return CompanyMatch(original, normalized, alias_match, 1.0, "alias_exact")

    exact: dict[str, str] = {
        normalize_company_text(company): company for company in lexicon.companies
    }
    if normalized in exact:
        return CompanyMatch(original, normalized, exact[normalized], 1.0, "canonical_exact")

    scored: list[tuple[float, str, str]] = []
    padded_value = f" {normalized} "
    for company in lexicon.companies:
        candidate = normalize_company_text(company)
        if not candidate:
            continue
        padded_candidate = f" {candidate} "
        # A one-word name ("galp", "amelia", "aki") stands for a longer one only
        # when the longer one starts with it ("Galp Energia", "Worten
        # Equipamentos"): inside a name it is usually a person's or a place's
        # ("Farmácia Amélia", "Talho Aki"), and matching it there invented a
        # seller conflict and a re-read.
        if len(candidate.split()) == 1 and padded_candidate in padded_value:
            if normalized.startswith(candidate + " "):
                scored.append((0.96, company, "prediction_contains_canonical"))
            continue
        if padded_value in padded_candidate and len(normalized) >= 4:
            coverage = len(normalized) / max(1, len(candidate))
            if coverage >= 0.55:
                scored.append((0.91, company, "canonical_contains_prediction"))
                continue
        similarity = SequenceMatcher(None, normalized, candidate).ratio()
        if similarity >= fuzzy_threshold:
            scored.append((similarity, company, "fuzzy"))

    if not scored:
        return CompanyMatch(original, normalized, "", 0.0, "unresolved")

    scored.sort(key=lambda item: (item[0], len(normalize_company_text(item[1]))), reverse=True)
    best_score, best_company, best_reason = scored[0]
    if len(scored) > 1 and best_score - scored[1][0] < ambiguity_margin:
        return CompanyMatch(original, normalized, "", best_score, "ambiguous")
    return CompanyMatch(original, normalized, best_company, best_score, best_reason)


def company_fallback_reasons(
    value: Any,
    match: CompanyMatch,
    *,
    policy: str = "aggressive",
) -> list[str]:
    if policy not in {"conservative", "aggressive"}:
        raise ValueError(f"Invalid company fallback policy: {policy!r}")
    raw = str(value or "").strip()
    reasons: list[str] = []
    if not raw:
        reasons.append("empty_company")
    if re.search(r"\b\d{4}[- ]\d{3}\b", raw) or (
        raw and sum(char.isdigit() for char in raw) / max(1, len(raw)) > 0.45
    ):
        reasons.append("looks_like_address_or_number")
    if policy == "aggressive" and raw and not match.matched:
        reasons.append("not_in_training_lexicon")
    return reasons


def company_crops(image: Image.Image) -> list[tuple[str, Image.Image]]:
    width, height = image.size
    return [
        ("full", image),  # the image itself: a re-read of it reuses its encoding
        ("header", image.crop((0, 0, width, max(1, int(height * 0.45))))),
        ("upper", image.crop((0, 0, width, max(1, int(height * 0.65))))),
    ]


def company_prompt() -> str:
    return (
        "Observe a fatura e identifique apenas o nome da empresa vendedora/emissora. "
        "A empresa costuma estar no logótipo ou cabeçalho. Não devolva morada, localidade, "
        "NIF, nome do cliente, número de fatura nem texto inventado. "
        'Responda só JSON válido: {"company":""}.'
    )


def company_prompt_messages() -> list[dict[str, Any]]:
    return [
        {
            "role": "system",
            "content": [
                {
                    "type": "text",
                    "text": "Extrai fielmente texto visível de faturas sem inventar.",
                }
            ],
        },
        {
            "role": "user",
            "content": [{"type": "image"}, {"type": "text", "text": company_prompt()}],
        },
    ]


def parse_company_candidate(
    raw_output: str,
    *,
    crop: str,
    lexicon: CompanyLexicon,
) -> CompanyCandidate:
    value = ""
    try:
        payload = json.loads(raw_output)
        if isinstance(payload, dict):
            value = str(payload.get("company", "") or "").strip()
    except (json.JSONDecodeError, TypeError):
        match = re.search(r'"company"\s*:\s*"([^"]*)"', raw_output)
        if match:
            value = match.group(1).strip()
    canonical = canonicalize_company(value, lexicon)
    return CompanyCandidate(
        crop=crop,
        value=value,
        raw_output=raw_output,
        canonical=canonical.canonical,
        confidence=canonical.confidence,
        reason=canonical.reason,
    )


def select_company_candidate(
    candidates: Iterable[CompanyCandidate],
    *,
    min_agreement: int = 2,
) -> tuple[str, int]:
    votes: dict[str, list[CompanyCandidate]] = {}
    display: dict[str, str] = {}
    for candidate in candidates:
        selected = candidate.canonical or candidate.value
        key = normalize_company_text(selected)
        if not key:
            continue
        votes.setdefault(key, []).append(candidate)
        display[key] = candidate.canonical or candidate.value.strip()
    if not votes:
        return "", 0
    ranked = sorted(
        votes.items(),
        key=lambda item: (
            len(item[1]),
            max((candidate.confidence for candidate in item[1]), default=0.0),
        ),
        reverse=True,
    )
    best_key, agreeing = ranked[0]
    if len(agreeing) < min_agreement:
        return "", len(agreeing)
    if len(ranked) > 1 and len(ranked[1][1]) == len(agreeing):
        return "", len(agreeing)
    return display[best_key], len(agreeing)
