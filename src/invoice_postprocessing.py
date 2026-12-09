"""Conservative, auditable normalization for extracted invoice fields."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Mapping

from invoice_company import CompanyLexicon, canonicalize_company
from invoice_nif_fallback import is_consumer_final_evidence, nif_digits, normalize_nif
from label_conventions import normalize_company_format


DEFAULT_COMPANY_REGISTRY = (
    Path(__file__).resolve().parents[1] / "config" / "company_by_nif.json"
)


def unique_registry_nif_correction(
    value: object,
    company_registry: Mapping[str, str],
) -> str | None:
    """Return the sole valid registry NIF one OCR digit away from ``value``.

    The correction is deliberately narrow: the original reading must contain
    exactly nine plausible digits, fail validation, and have exactly one
    Hamming-distance-one match in the verified seller registry.
    """

    digits = nif_digits(value)
    if digits is None or normalize_nif(digits) is not None:
        return None
    matches = [
        candidate
        for candidate in company_registry
        if len(candidate) == 9
        and sum(left != right for left, right in zip(digits, candidate)) == 1
    ]
    return matches[0] if len(matches) == 1 else None


def load_company_registry(path: Path | None = None) -> dict[str, str]:
    registry_path = path or DEFAULT_COMPANY_REGISTRY
    if not registry_path.exists():
        return {}
    value = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("The company registry must be a JSON object")
    registry: dict[str, str] = {}
    for raw_nif, raw_company in value.items():
        nif = normalize_nif(raw_nif)
        company = " ".join(str(raw_company or "").strip().split())
        if nif is None:
            raise ValueError(f"Invalid tax ID in company registry: {raw_nif}")
        if not company:
            raise ValueError(f"Empty name in company registry: {raw_nif}")
        registry[nif] = company
    return registry


_REGISTRY_CACHE: dict[tuple[str, int | None], dict[str, str]] = {}
_REGISTRY_LOCK = threading.Lock()


def cached_company_registry(path: Path | None = None) -> dict[str, str]:
    """``load_company_registry``, read again only when the file changes (a copy each call)."""

    registry_path = Path(path or DEFAULT_COMPANY_REGISTRY)
    try:
        mtime: int | None = registry_path.stat().st_mtime_ns
    except OSError:
        mtime = None
    key = (str(registry_path), mtime)
    with _REGISTRY_LOCK:
        cached = _REGISTRY_CACHE.get(key)
        if cached is None:
            cached = load_company_registry(registry_path)
            _REGISTRY_CACHE.clear()
            _REGISTRY_CACHE[key] = cached
        return dict(cached)


def save_company_mapping(
    nif: str,
    company: str,
    path: Path | None = None,
) -> dict[str, str]:
    """Persist one human-verified seller mapping using an atomic replacement."""

    normalized_nif = normalize_nif(nif)
    normalized_company = " ".join(str(company or "").strip().split())
    if normalized_nif is None:
        raise ValueError("The seller tax ID is invalid")
    if not normalized_company:
        raise ValueError("The company name cannot be empty")
    registry_path = path or DEFAULT_COMPANY_REGISTRY
    registry = load_company_registry(registry_path)
    registry[normalized_nif] = normalized_company
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = registry_path.with_suffix(registry_path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(dict(sorted(registry.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(registry_path)
    return registry


def postprocess_prediction(
    prediction: Mapping[str, Any],
    company_registry: Mapping[str, str] | None = None,
    company_lexicon: CompanyLexicon | None = None,
    *,
    normalize_pt_nifs: bool = True,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Normalize only values that can be changed without guessing.

    Invalid NIF readings are preserved unless a verified seller registry has
    exactly one valid candidate one OCR digit away. Company canonicalization is
    applied only when a valid seller NIF exists in the explicit registry.
    """

    result = {
        key: " ".join(str(value or "").strip().split())
        for key, value in prediction.items()
    }
    changes: dict[str, dict[str, str]] = {}
    for field in ("nif_seller", "nif_buyer"):
        original = result.get(field, "")
        if field == "nif_buyer" and is_consumer_final_evidence(original) and not any(
            char.isdigit() for char in original
        ):
            result[field] = ""
            changes[field] = {"from": original, "to": "", "reason": "consumer_final_without_number"}
            continue
        normalized = normalize_nif(original) if normalize_pt_nifs else None
        if normalized and normalized != original:
            result[field] = normalized
            changes[field] = {"from": original, "to": normalized, "reason": "valid_nif"}

    registry = company_registry or {}
    seller_raw = result.get("nif_seller", "")
    if normalize_pt_nifs and normalize_nif(seller_raw) is None:
        corrected_seller = unique_registry_nif_correction(seller_raw, registry)
        if corrected_seller:
            result["nif_seller"] = corrected_seller
            changes["nif_seller"] = {
                "from": seller_raw,
                "to": corrected_seller,
                "reason": "unique_registry_hamming_1",
            }
    seller = normalize_nif(result.get("nif_seller", "")) if normalize_pt_nifs else None
    canonical_company = registry.get(seller or "")
    company_raw = result.get("company", "")
    company_match = None
    if canonical_company and result.get("company", "") != canonical_company:
        original = company_raw
        result["company"] = canonical_company
        changes["company"] = {
            "from": original,
            "to": canonical_company,
            "reason": f"seller_nif:{seller}",
        }
    elif company_lexicon is not None:
        company_match = canonicalize_company(company_raw, company_lexicon)
        if company_match.matched and company_raw != company_match.canonical:
            result["company"] = company_match.canonical
            changes["company"] = {
                "from": company_raw,
                "to": company_match.canonical,
                "reason": company_match.reason,
            }

    # The label convention (src/label_conventions.py): lowercase, legal forms
    # without dots, no trailing punctuation. It never changes which company is named.
    formatted = normalize_company_format(result.get("company", ""))
    if formatted != result.get("company", ""):
        earlier = changes.get("company")
        changes["company"] = {
            "from": earlier["from"] if earlier else result.get("company", ""),
            "to": formatted,
            "reason": f"{earlier['reason']}+format" if earlier else "canonical_format",
        }
        result["company"] = formatted

    return result, {
        "applied": bool(changes),
        "changes": changes,
        "seller_nif_for_company": seller or "",
        "company_raw": company_raw,
        "company_match": company_match.to_dict() if company_match else None,
    }
