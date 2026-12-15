"""Qwen3-VL invoice extraction on llama-server: the fields, their re-reads, the items.

app/engine.py drives it: ``load_runtime`` (the served model and its
processor), ``predict_invoice_image`` (the fields, with the tax ID and company
re-reads), ``extract_items`` and ``categorize_items``. The batch CLI, the
transformers backend and the re-reads talão never enabled (total, VAT crops,
seller header, invoice number) live in the training repository,
sm-fine-tuning.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

from llama_server_client import DEFAULT_SERVER_URL, LlamaServerModel, hit_token_limit
from invoice_total_fallback import normalize_total, total_invalid_reason
from invoice_iva_fallback import (
    format_iva_amount,
    normalize_iva_component,
    parse_iva_components,
    sum_iva_components,
)
from invoice_nif_fallback import (
    NifCandidate,
    consumer_final_agreement,
    is_consumer_final_buyer,
    nif_crops,
    nif_prompt_messages,
    normalize_nif,
    parse_nif_output,
    reconstruct_nif_from_noisy_candidates,
    resolve_nif_value,
    select_nif_candidate,
    select_single_valid_candidate,
)
from invoice_number_fallback import invoice_number_invalid_reason, normalize_invoice_number
from invoice_company import (
    CompanyLexicon,
    cached_deployment_company_lexicon,
    canonicalize_company,
    company_crops,
    company_fallback_reasons,
    company_prompt_messages,
    parse_company_candidate,
    select_company_candidate,
)
from invoice_postprocessing import cached_company_registry, postprocess_prediction
from invoice_preprocessing import prepare_invoice_image
from qwen_processor import load_processor
from invoice_items import (
    FALLBACK_CATEGORY,
    apply_food_service,
    category_messages,
    items_messages,
    items_total_check,
    keyword_category,
    parse_category_output,
    parse_items_output,
    receipt_category,
    section_category,
)
from invoice_currency import normalize_currency
from invoice_confidence import (
    fallback_resolution,
    iva_fallback_reasons as iva_confidence_reasons,
    nif_confidence_reasons,
)
from qwen_invoice_utils import parse_json_output, prompt_messages


# Requests one reading sends llama-server at once (it has four slots).
MAX_CONCURRENT_REQUESTS = 4


def generate_text(
    model: LlamaServerModel,
    processor: Any,
    prompt: str,
    image: Image.Image,
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> str:
    """One greedy generation with ``image`` at most ``max_pixels`` (the processor's budget if None)."""

    return model.generate(processor, prompt, image, max_new_tokens, max_pixels=max_pixels)


def generate_text_only(model: LlamaServerModel, processor: Any, prompt: str, max_new_tokens: int) -> str:
    return model.generate_text_only(prompt, max_new_tokens)


def extract_items(
    model: Any,
    processor: Any,
    image: Image.Image,
    *,
    total: str = "",
    company: str = "",
    categorize: bool = True,
    max_new_tokens: int = 1536,
    max_pixels: int | None = None,
) -> dict[str, Any]:
    """Read the purchased lines of an upright receipt and give each a category.

    ``image`` must be the image the field extraction used (after orientation
    and receipt focus). Independent of the eight fields: nothing here changes
    the prediction.
    """

    started = time.perf_counter()
    prompt = processor.apply_chat_template(items_messages(), tokenize=False, add_generation_prompt=True)
    raw_items = generate_text(model, processor, prompt, image, max_new_tokens, max_pixels)
    # A long receipt can fill the budget: the lines read before the cut are kept.
    truncated = hit_token_limit(raw_items)
    items = parse_items_output(raw_items)
    timings = {"items_seconds": time.perf_counter() - started, "category_seconds": 0.0}
    raw_categories = ""
    categories_ok = None
    if categorize and items:
        categorized = categorize_items(model, processor, items, company=company)
        raw_categories = categorized["raw_categories"]
        categories_ok = categorized["categories_parsed"]
        timings["category_seconds"] = categorized["category_seconds"]
    return {
        "items": items,
        "total_check": items_total_check(items, total),
        "receipt_category": receipt_category(items) if categorize else {},
        "categories_parsed": categories_ok,
        "raw_items": raw_items,
        "raw_categories": raw_categories,
        "truncated": truncated,
        "max_new_tokens": max_new_tokens,
        "timings": timings,
    }


def categorize_items(model: Any, processor: Any, items: list[dict[str, Any]], *, company: str = "") -> dict[str, Any]:
    """Give each read item a category in place (a short text-only pass).

    Separate from reading the items, so the lines can be read while the eight
    fields are being read, and categorised once the company is known.
    """

    started = time.perf_counter()
    if not items:
        return {"raw_categories": "", "categories_parsed": None, "category_seconds": 0.0}
    category_prompt = processor.apply_chat_template(
        category_messages(
            [item["description"] for item in items],
            company,
            [item.get("section", "") for item in items],
        ),
        tokenize=False,
        add_generation_prompt=True,
    )
    raw_categories = generate_text_only(
        model, processor, category_prompt, max_new_tokens=16 * len(items) + 32
    )
    categories = parse_category_output(raw_categories, len(items))
    for item, category in zip(items, categories or [FALLBACK_CATEGORY] * len(items)):
        # Item words ("gato", "diesel") first, then the printed section, then the model.
        item["category"] = (
            keyword_category(item["description"])
            or section_category(item.get("section", ""))
            or category
        )
    # Then the place: in a restaurant, café or bar, food and drink are "restauração".
    food_service = apply_food_service(items, company)
    return {"raw_categories": raw_categories, "categories_parsed": categories is not None,
            "food_service": food_service, "category_seconds": time.perf_counter() - started}


def generate_text_batch(
    model: LlamaServerModel,
    processor: Any,
    prompt: str,
    images: list[Image.Image],
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> list[str]:
    """The same prompt on several crops, sent to llama-server's slots at the same
    time (at most MAX_CONCURRENT_REQUESTS); the answers keep the order of ``images``."""

    if len(images) == 1:
        return [generate_text(model, processor, prompt, images[0], max_new_tokens, max_pixels)]
    workers = max(1, min(MAX_CONCURRENT_REQUESTS, len(images), getattr(model, "slots", 1)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(
            lambda image: generate_text(model, processor, prompt, image, max_new_tokens, max_pixels), images))


def recover_company(
    model: Any,
    processor: Any,
    image: Image.Image,
    lexicon: CompanyLexicon,
    max_new_tokens: int,
    min_agreement: int,
    batch_size: int,
    max_pixels: int | None = None,
) -> tuple[str | None, dict[str, Any]]:
    crops = company_crops(image)
    prompt = processor.apply_chat_template(
        company_prompt_messages(), tokenize=False, add_generation_prompt=True
    )
    candidates = []
    used_batch = False
    for start in range(0, len(crops), batch_size):
        chunk = crops[start : start + batch_size]
        raw_outputs = generate_text_batch(
            model,
            processor,
            prompt,
            [crop for _, crop in chunk],
            max_new_tokens,
            max_pixels,
        )
        used_batch = used_batch or len(chunk) > 1
        for (crop_name, _), raw_output in zip(chunk, raw_outputs):
            candidates.append(
                parse_company_candidate(
                    raw_output, crop=crop_name, lexicon=lexicon
                )
            )
        selected, agreement = select_company_candidate(
            candidates, min_agreement=min_agreement
        )
        if selected:
            break
    else:
        selected, agreement = select_company_candidate(
            candidates, min_agreement=min_agreement
        )
    return selected or None, {
        "selected": selected or "",
        "agreement": agreement,
        "used_batch": used_batch,
        "candidates": [candidate.to_dict() for candidate in candidates],
        "applied": bool(selected),
    }


def recover_nif_roles(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int,
    min_agreement: int,
    batch_size: int = 2,
    roles: tuple[str, ...] = ("seller", "buyer"),
    single_valid_roles: tuple[str, ...] = (),
    exclude: dict[str, str] | None = None,
    max_pixels: int | None = None,
) -> dict[str, Any]:
    """Re-read tax IDs on crops. For ``single_valid_roles`` (roles whose first
    reading failed the checksum), one valid reading suffices when no other
    valid reading contradicts it; ``exclude`` holds the other party's tax ID."""
    exclude = exclude or {}
    crops = nif_crops(image)
    prompts = {
        role: processor.apply_chat_template(
            nif_prompt_messages(role), tokenize=False, add_generation_prompt=True
        )
        for role in ("seller", "buyer")
    }
    candidates: dict[str, list[NifCandidate]] = {"seller": [], "buyer": []}

    role_crops = {
        "seller": ("header", "upper"),
        # The first batch detects retail receipts that explicitly identify the
        # buyer as "Consumidor Final". The second covers lower customer blocks.
        "buyer": ("header", "upper", "customer", "buyer_detail"),
    }
    selected: dict[str, str | None] = {"seller": None, "buyer": None}
    agreement = {"seller": 0, "buyer": 0}
    single_valid = {"seller": False, "buyer": False}
    batching_used: dict[str, bool] = {}

    def read_role(role: str) -> None:
        # Each role writes only its own entries, so the roles can run at once.
        crop_names = role_crops[role]
        field = f"nif_{role}"
        evidence_field = f"{role}_evidence"
        for start in range(0, len(crop_names), batch_size):
            names = crop_names[start : start + batch_size]
            raw_outputs = generate_text_batch(
                model=model,
                processor=processor,
                prompt=prompts[role],
                images=[crops[name] for name in names],
                max_new_tokens=max_new_tokens,
                max_pixels=max_pixels,
            )
            batching_used[role] = batching_used.get(role, False) or len(names) > 1
            for crop_name, raw in zip(names, raw_outputs):
                values = parse_nif_output(raw)
                evidence = values.get(evidence_field, "")
                value, normalized = resolve_nif_value(values.get(field, ""), evidence)
                candidates[role].append(
                    NifCandidate(
                        role=role,
                        crop=crop_name,
                        raw_output=raw,
                        value=value,
                        normalized=normalized,
                        evidence=evidence,
                    )
                )
            selected[role], agreement[role] = select_nif_candidate(
                candidates[role], min_agreement
            )
            if selected[role] is None:
                selected[role], agreement[role] = reconstruct_nif_from_noisy_candidates(
                    candidates[role], min_agreement
                )
            if selected[role] is not None:
                break

            if (
                role == "buyer"
                and consumer_final_agreement(candidates[role]) >= min_agreement
            ):
                break
        if (
            selected[role] is None
            and role in single_valid_roles
            and consumer_final_agreement(candidates[role]) == 0
        ):
            selected[role] = select_single_valid_candidate(
                candidates[role], exclude.get(role, "")
            )
            if selected[role] is not None:
                agreement[role] = 1
                single_valid[role] = True

    if len(roles) > 1:
        # The seller and buyer re-reads are independent: both on the server's slots at once.
        with ThreadPoolExecutor(max_workers=len(roles)) as pool:
            list(pool.map(read_role, roles))
    else:
        for role in roles:
            read_role(role)
    used_batching = any(batching_used.values())

    buyer_consumer_final_agreement = consumer_final_agreement(candidates["buyer"])
    return {
        "selected": {role: value or "" for role, value in selected.items()},
        "agreement": agreement,
        "single_valid": single_valid,
        "min_agreement": min_agreement,
        "batch_size": batch_size,
        "used_batching": used_batching,
        "buyer_consumer_final": (
            buyer_consumer_final_agreement >= min_agreement
        ),
        "buyer_consumer_final_agreement": buyer_consumer_final_agreement,
        "candidates": {
            role: [
                {
                    "crop": candidate.crop,
                    "value": candidate.value,
                    "normalized": candidate.normalized,
                    "evidence": candidate.evidence,
                    "raw_output": candidate.raw_output,
                }
                for candidate in role_candidates
            ]
            for role, role_candidates in candidates.items()
        },
    }


def recover_nif_pair_once(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> dict[str, Any]:
    """Resolve a suspected role swap with one focused full-image generation."""

    prompt = processor.apply_chat_template(
        nif_prompt_messages(), tokenize=False, add_generation_prompt=True
    )
    raw = generate_text(model, processor, prompt, image, max_new_tokens, max_pixels)
    values = parse_nif_output(raw)
    selected: dict[str, str] = {}
    candidates: dict[str, list[dict[str, Any]]] = {"seller": [], "buyer": []}
    agreement: dict[str, int] = {}
    for role in ("seller", "buyer"):
        field = f"nif_{role}"
        evidence = values.get(f"{role}_evidence", "")
        value, normalized = resolve_nif_value(values.get(field, ""), evidence)
        selected[role] = normalized or ""
        agreement[role] = int(normalized is not None)
        candidates[role].append(
            {
                "crop": "full_role_check",
                "value": value,
                "normalized": normalized,
                "evidence": evidence,
                "raw_output": raw,
            }
        )
    return {
        "selected": selected,
        "agreement": agreement,
        "min_agreement": 1,
        "batch_size": 1,
        "used_batching": False,
        "cross_check": "original_prediction",
        "candidates": candidates,
    }


def load_runtime(
    adapter: Path,
    min_pixels: int,
    max_pixels: int,
    server_url: str = DEFAULT_SERVER_URL,
    timeout: float = 600,
) -> tuple[LlamaServerModel, Any]:
    """The llama-server model and the processor (chat template and resize rule) of ``adapter``.

    ``adapter`` is a model's processor folder (models/<id>/processor): the
    LoRA adapter's config, the tokenizer files and the image processor's.
    ``timeout`` is each request's, in seconds.
    """

    processor = load_processor(adapter, min_pixels=min_pixels, max_pixels=max_pixels)
    return LlamaServerModel(server_url, timeout=timeout), processor


def predict_invoice_image(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int = 512,
    iva_single_pass: bool = False,
    nif_fallback: bool = False,
    nif_fallback_max_new_tokens: int = 96,
    nif_fallback_min_agreement: int = 2,
    nif_single_valid: bool = True,
    company_fallback: bool = False,
    company_fallback_max_new_tokens: int = 64,
    company_fallback_min_agreement: int = 2,
    company_fallback_policy: str = "conservative",
    fallback_batch_size: int = 2,
    postprocess: bool = True,
    company_registry: dict[str, str] | None = None,
    company_lexicon: CompanyLexicon | None = None,
    prompt_version: str = "v2",
    image_focus: str = "none",
    primary_max_pixels: int | None = None,
    fallback_max_pixels: int | None = None,
    preprocessing: dict[str, Any] | None = None,
    primary_raw: str | None = None,
) -> dict[str, Any]:
    """Read the fields of one upright invoice photo, with the enabled re-reads.

    ``preprocessing``: ``image`` was already prepared (``prepare_invoice_image``
    with ``image_focus``) and this is its audit, so it is not cropped again.
    ``primary_raw``: the main answer for this image and prompt, already
    generated (the engine's orientation probe); only the re-reads run.
    """

    if nif_fallback_min_agreement < 1:
        raise ValueError("nif_fallback_min_agreement must be at least 1")
    if company_fallback_min_agreement < 1:
        raise ValueError("company_fallback_min_agreement must be at least 1")
    if company_fallback_policy not in {"conservative", "aggressive"}:
        raise ValueError("company_fallback_policy must be conservative or aggressive")
    if fallback_batch_size < 1:
        raise ValueError("fallback_batch_size must be at least 1")
    # The existing crop prompts and NIF checksum logic are Portugal-specific.
    # Keep the international path to one pass until multilingual fallbacks exist.
    international_fallbacks_suppressed = prompt_version == "v4"
    if international_fallbacks_suppressed:
        nif_fallback = False
        company_fallback = False
    resolution_audit = fallback_resolution(primary_max_pixels, fallback_max_pixels)
    if international_fallbacks_suppressed:
        registry = {}
        lexicon = CompanyLexicon(companies=(), aliases={})
    else:
        registry = company_registry if company_registry is not None else cached_company_registry()
        lexicon = (
            company_lexicon
            if company_lexicon is not None
            else cached_deployment_company_lexicon()
        )
    if preprocessing is not None:
        working_image, preprocessing_audit = image, preprocessing
    else:
        working_image, preprocessing_audit = prepare_invoice_image(image, image_focus)
    prediction_started = time.perf_counter()
    if primary_raw is None:
        prompt = processor.apply_chat_template(
            prompt_messages(prompt_version, include_iva_rows=iva_single_pass),
            tokenize=False,
            add_generation_prompt=True,
        )
        raw = generate_text(model, processor, prompt, working_image, max_new_tokens, primary_max_pixels)
    else:
        raw = primary_raw
    timings: dict[str, float] = {
        "primary_seconds": time.perf_counter() - prediction_started,
    }
    prediction = parse_json_output(
        raw, extra_fields=("currency",) if prompt_version == "v4" else ()
    )
    if prompt_version == "v4":
        prediction["currency"] = normalize_currency(
            prediction["currency"], amount_text=prediction["total"]
        )
    original_total = prediction["total"]
    total_audit: dict[str, Any] = {
        "reason": total_invalid_reason(original_total) or "",
        "original": original_total,
        "normalized_original": normalize_total(original_total) or "",
    }
    if total_audit["normalized_original"]:
        prediction["total"] = total_audit["normalized_original"]

    original_iva = prediction["iva_amount"]
    normalized_iva = normalize_iva_component(original_iva, allow_negative=True)
    single_pass_components = (
        parse_iva_components(raw, require_rows=True) if iva_single_pass else ()
    )
    single_pass_iva = sum_iva_components(single_pass_components)
    iva_reasons = iva_confidence_reasons(original_iva, single_pass_components)
    single_pass_audit: dict[str, Any] = {
        "enabled": iva_single_pass,
        "valid": single_pass_iva is not None,
        "components": list(single_pass_components),
        "selected": single_pass_iva or "",
        "reasons": iva_reasons,
        "original": original_iva,
        "applied": False,
    }
    if normalized_iva is not None:
        prediction["iva_amount"] = format_iva_amount(normalized_iva)
    if single_pass_iva is not None and "probably_incomplete_iva_rows" not in iva_reasons:
        single_pass_audit["applied"] = single_pass_iva != prediction["iva_amount"]
        prediction["iva_amount"] = single_pass_iva

    # "Consumidor Final" or 999999990 in the buyer field names no buyer: clear
    # it before deciding on re-reads, which would otherwise chase a tax ID
    # that is not printed.
    buyer_placeholder = ""
    if not international_fallbacks_suppressed and is_consumer_final_buyer(prediction["nif_buyer"]):
        buyer_placeholder, prediction["nif_buyer"] = prediction["nif_buyer"], ""
    original_nifs = {
        "seller": prediction["nif_seller"],
        "buyer": prediction["nif_buyer"],
    }
    nif_reasons = nif_confidence_reasons(
        original_nifs["seller"],
        original_nifs["buyer"],
        prediction.get("company", ""),
        company_registry=registry,
        company_lexicon=lexicon,
    )
    nif_audit: dict[str, Any] = {
        "triggered": False,
        "reasons": nif_reasons,
        "original": dict(original_nifs),
        "normalized_original": {
            role: normalize_nif(value) or "" for role, value in original_nifs.items()
        },
        "applied": False,
        "changes": {},
    }
    if buyer_placeholder:
        nif_audit["buyer_placeholder_cleared"] = buyer_placeholder
    if nif_fallback and nif_reasons:
        possible_role_swap = "possible_role_swap" in nif_reasons
        if possible_role_swap:
            recovery = recover_nif_pair_once(
                model=model,
                processor=processor,
                image=working_image,
                max_new_tokens=nif_fallback_max_new_tokens,
                max_pixels=fallback_max_pixels,
            )
        else:
            roles: list[str] = []
            if "duplicate_nif" in nif_reasons:
                roles = ["seller", "buyer"]
            else:
                if any(reason in nif_reasons for reason in ("missing_seller", "invalid_seller")):
                    roles.append("seller")
                if "seller_company_conflict" in nif_reasons and "seller" not in roles:
                    roles.append("seller")
                if "invalid_buyer" in nif_reasons:
                    roles.append("buyer")
            recovery = recover_nif_roles(
                model=model,
                processor=processor,
                image=working_image,
                max_new_tokens=nif_fallback_max_new_tokens,
                min_agreement=nif_fallback_min_agreement,
                batch_size=fallback_batch_size,
                roles=tuple(roles),
                single_valid_roles=tuple(
                    role for role in roles
                    if nif_single_valid
                    and f"invalid_{role}" in nif_reasons
                    and "duplicate_nif" not in nif_reasons
                ),
                exclude={
                    "seller": normalize_nif(original_nifs["buyer"]) or "",
                    "buyer": normalize_nif(original_nifs["seller"]) or "",
                },
                max_pixels=fallback_max_pixels,
            )
        selected_nifs = recovery["selected"]
        changes: dict[str, dict[str, str]] = {}
        pair_required = "duplicate_nif" in nif_reasons or possible_role_swap
        pair_is_safe = (
            bool(selected_nifs["seller"])
            and bool(selected_nifs["buyer"])
            and selected_nifs["seller"] != selected_nifs["buyer"]
        )
        roles_to_apply: list[str] = []
        original_buyer = normalize_nif(original_nifs["buyer"])
        if (
            possible_role_swap
            and selected_nifs["seller"] == original_buyer
            and not selected_nifs["buyer"]
        ):
            changes["nif_seller"] = {
                "from": original_nifs["seller"],
                "to": selected_nifs["seller"],
            }
            changes["nif_buyer"] = {
                "from": original_nifs["buyer"],
                "to": "",
            }
            prediction["nif_seller"] = selected_nifs["seller"]
            prediction["nif_buyer"] = ""
        elif pair_required and pair_is_safe:
            roles_to_apply = ["seller", "buyer"]
        elif not pair_required:
            if any(
                reason in nif_reasons
                for reason in (
                    "missing_seller",
                    "invalid_seller",
                    "seller_company_conflict",
                )
            ):
                roles_to_apply.append("seller")
            if "invalid_buyer" in nif_reasons:
                roles_to_apply.append("buyer")
        for role in roles_to_apply:
            selected_value = selected_nifs[role]
            if selected_value and selected_value != normalize_nif(original_nifs[role]):
                field = f"nif_{role}"
                changes[field] = {
                    "from": original_nifs[role],
                    "to": selected_value,
                }
                prediction[field] = selected_value
        if (
            not pair_required
            and "invalid_buyer" in nif_reasons
            and not selected_nifs["buyer"]
            and recovery.get("buyer_consumer_final")
        ):
            changes["nif_buyer"] = {
                "from": original_nifs["buyer"],
                "to": "",
                "reason": "consumer_final_consensus",
            }
            prediction["nif_buyer"] = ""
        nif_audit = {
            "triggered": True,
            "reasons": nif_reasons,
            "original": dict(original_nifs),
            "normalized_original": {
                role: normalize_nif(value) or "" for role, value in original_nifs.items()
            },
            **recovery,
            "applied": bool(changes),
            "changes": changes,
        }
        if buyer_placeholder:
            nif_audit["buyer_placeholder_cleared"] = buyer_placeholder

    original_invoice_number = prediction["invoice_number"]
    if invoice_number_invalid_reason(original_invoice_number) is None:
        prediction["invoice_number"] = (
            normalize_invoice_number(original_invoice_number) or original_invoice_number
        )

    original_company = prediction.get("company", "")
    company_match = canonicalize_company(original_company, lexicon)
    seller_nif = normalize_nif(prediction.get("nif_seller", ""))
    registry_company = registry.get(seller_nif or "")
    company_reasons = (
        []
        if registry_company
        else company_fallback_reasons(
            original_company,
            company_match,
            policy=company_fallback_policy,
        )
    )
    company_audit: dict[str, Any] = {
        "triggered": False,
        "reasons": company_reasons,
        "original": original_company,
        "initial_match": company_match.to_dict(),
        "registry_company": registry_company or "",
        "policy": company_fallback_policy,
        "applied": False,
    }
    if company_fallback and company_reasons:
        selected_company, recovery_audit = recover_company(
            model=model,
            processor=processor,
            image=working_image,
            lexicon=lexicon,
            max_new_tokens=company_fallback_max_new_tokens,
            min_agreement=company_fallback_min_agreement,
            batch_size=fallback_batch_size,
            max_pixels=fallback_max_pixels,
        )
        company_audit = {
            "triggered": True,
            "reasons": company_reasons,
            "original": original_company,
            "initial_match": company_match.to_dict(),
            "registry_company": "",
            "policy": company_fallback_policy,
            **recovery_audit,
        }
        if selected_company:
            prediction["company"] = selected_company

    postprocessing_audit: dict[str, Any] = {"applied": False, "changes": {}}
    if postprocess:
        seller_conflict_unresolved = (
            "seller_company_conflict" in nif_reasons
            and "nif_seller" not in nif_audit.get("changes", {})
        )
        prediction, postprocessing_audit = postprocess_prediction(
            prediction,
            company_registry={} if seller_conflict_unresolved else registry,
            company_lexicon=lexicon,
            normalize_pt_nifs=not international_fallbacks_suppressed,
        )
        postprocessing_audit["seller_company_conflict_unresolved"] = (
            seller_conflict_unresolved
        )
    resolution_audit["escalated"] = bool(
        resolution_audit["adaptive"] and (nif_audit["triggered"] or company_audit["triggered"])
    )
    return {
        "prediction": prediction,
        "raw_output": raw,
        "total": total_audit,
        "iva_single_pass": single_pass_audit,
        "nif_fallback": nif_audit,
        "company_fallback": company_audit,
        "postprocessing": postprocessing_audit,
        "preprocessing": preprocessing_audit,
        "resolution": resolution_audit,
        "international_fallbacks_suppressed": international_fallbacks_suppressed,
        # The main answer stopped at max_new_tokens: fields after the cut are empty.
        "truncated": hit_token_limit(raw),
        "primary_reused": primary_raw is not None,
        "timings": timings,
    }
