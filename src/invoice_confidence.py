"""Cheap confidence checks used to trigger focused invoice fallbacks."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable, Mapping

from invoice_company import CompanyLexicon, canonicalize_company, normalize_company_text
from invoice_iva_fallback import normalize_iva_component, sum_iva_components
from invoice_nif_fallback import nif_fallback_reasons, normalize_nif


IVA_COMPLETENESS_TOLERANCE = Decimal("0.03")


def iva_fallback_reasons(
    original: Any,
    components: Iterable[str],
    *,
    policy: str = "invalid",
) -> list[str]:
    """Identify invalid or probably incomplete VAT rows without another model call.

    ``invalid`` only reacts to an invalid printed value or to rows whose sum is
    lower than the model's own total. ``strict`` also requests a focused crop
    when a non-empty top-level IVA value has no structured rows.
    """

    if policy not in {"invalid", "strict"}:
        raise ValueError("policy must be invalid or strict")
    component_values = tuple(components)
    original_text = str(original or "").strip()
    original_amount = normalize_iva_component(original)
    summed_text = sum_iva_components(component_values)
    summed_amount = normalize_iva_component(summed_text) if summed_text else None
    reasons: list[str] = []
    if original_text and original_amount is None:
        reasons.append("invalid_iva")
    if original_amount is not None and summed_amount is not None:
        if original_amount - summed_amount > IVA_COMPLETENESS_TOLERANCE:
            reasons.append("probably_incomplete_iva_rows")
    elif policy == "strict" and original_amount is not None:
        reasons.append("missing_iva_rows")
    return reasons


def nif_confidence_reasons(
    seller: Any,
    buyer: Any,
    company: Any,
    *,
    company_registry: Mapping[str, str],
    company_lexicon: CompanyLexicon,
) -> list[str]:
    """Extend checksum checks with a conservative seller/company consistency test."""

    reasons = nif_fallback_reasons(seller, buyer)
    normalized_seller = normalize_nif(seller)
    raw_company = str(company or "").strip()
    if not normalized_seller or not raw_company:
        return reasons

    company_match = canonicalize_company(raw_company, company_lexicon)
    predicted_company = normalize_company_text(
        company_match.canonical or raw_company
    )
    registered_for_seller = company_registry.get(normalized_seller)
    if registered_for_seller:
        registered_match = canonicalize_company(registered_for_seller, company_lexicon)
        registered_company = normalize_company_text(
            registered_match.canonical or registered_for_seller
        )
        if predicted_company and registered_company != predicted_company:
            reasons.append("seller_company_conflict")
            return reasons

    matching_registered_nifs = {
        nif
        for nif, registered_company in company_registry.items()
        if normalize_company_text(
            canonicalize_company(registered_company, company_lexicon).canonical
            or registered_company
        )
        == predicted_company
    }
    if matching_registered_nifs and normalized_seller not in matching_registered_nifs:
        reasons.append("seller_company_conflict")
    return reasons


def fallback_resolution(
    primary_max_pixels: int | None,
    fallback_max_pixels: int | None,
) -> dict[str, Any]:
    primary = int(primary_max_pixels or 0)
    fallback = int(fallback_max_pixels or primary)
    if primary < 0 or fallback < 0:
        raise ValueError("Resolutions cannot be negative")
    if primary and fallback and fallback < primary:
        raise ValueError("fallback_max_pixels cannot be lower than primary_max_pixels")
    return {
        "primary_max_pixels": primary,
        "fallback_max_pixels": fallback,
        "adaptive": bool(primary and fallback > primary),
    }
