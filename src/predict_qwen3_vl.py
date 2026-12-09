"""Run Qwen3-VL base or LoRA invoice extraction and emit evaluator-compatible JSONL."""

from __future__ import annotations

import argparse
import json
import os
import time
import types
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", str((Path.cwd() / "artifacts" / "hf_home").resolve()))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

from PIL import Image

# PyTorch, transformers' model classes, peft and tqdm are imported only by the
# transformers backend and main(): the llama-server path (app/engine.py) never
# needs them, and importing them took about 10 s.
from llama_server_client import DEFAULT_SERVER_URL, LlamaServerModel, hit_token_limit
from invoice_total_fallback import (
    TotalCandidate,
    normalize_total,
    select_total_candidate,
    total_crops,
    total_invalid_reason,
)
from invoice_iva_fallback import (
    IvaCandidate,
    format_iva_amount,
    iva_crops,
    iva_fast_crop,
    iva_prompt_messages,
    normalize_iva_component,
    parse_iva_components,
    select_iva_candidate,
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
from invoice_number_fallback import (
    InvoiceNumberCandidate,
    invoice_number_crops,
    invoice_number_invalid_reason,
    invoice_number_prompt_messages,
    normalize_invoice_number,
    parse_invoice_number_output,
    select_invoice_number_candidate,
)
from invoice_company import (
    DEFAULT_COMPANY_ALIASES,
    DEFAULT_COMPANY_LEXICON,
    CompanyLexicon,
    canonicalize_company,
    company_crops,
    company_fallback_reasons,
    company_prompt_messages,
    cached_deployment_company_lexicon,
    load_company_lexicon,
    parse_company_candidate,
    select_company_candidate,
)
from invoice_postprocessing import (
    DEFAULT_COMPANY_REGISTRY,
    cached_company_registry,
    load_company_registry,
    postprocess_prediction,
)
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
from invoice_orientation import (
    ORIENTATION_MODES,
    orientation_candidates,
    predict_with_orientation,
)
from invoice_confidence import (
    fallback_resolution,
    iva_fallback_reasons as iva_confidence_reasons,
    nif_confidence_reasons,
)
from qwen_invoice_utils import (
    FIELDS,
    load_metadata,
    parse_json_output,
    prompt_messages,
    seller_prompt_messages,
    total_prompt_messages,
)


BACKENDS = ("transformers", "llama-server")
# Requests one reading sends llama-server at once (it has four slots).
MAX_CONCURRENT_REQUESTS = 4


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--base-model", default="Qwen/Qwen3-VL-2B-Instruct")
    parser.add_argument("--cache-dir", type=Path, default=Path("artifacts/hf_cache"))
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Resume an existing JSONL, skipping completed sample IDs.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--sample-id",
        action="append",
        help="Processa apenas este sample_id; pode ser repetido.",
    )
    parser.add_argument("--min-pixels", type=int, default=64 * 28 * 28)
    parser.add_argument("--max-pixels", type=int, default=384 * 28 * 28)
    parser.add_argument(
        "--fallback-max-pixels",
        type=int,
        help="Resolution used only for crops; must be >= max-pixels.",
    )
    parser.add_argument("--max-new-tokens", type=int, default=256)
    parser.add_argument("--precision", choices=("4bit", "fp16"), default="4bit")
    parser.add_argument(
        "--backend",
        choices=BACKENDS,
        default="transformers",
        help=(
            "llama-server sends generation to a running llama.cpp server with the "
            "GGUF model (see scripts/start_llama_server.ps1); --adapter then only "
            "supplies the processor and must match the served model."
        ),
    )
    parser.add_argument("--llama-server-url", default=DEFAULT_SERVER_URL)
    parser.add_argument(
        "--extract-items",
        action="store_true",
        help="Also read the purchased lines (one more pass on the upright receipt).",
    )
    parser.add_argument(
        "--categorize-items",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="With --extract-items, give each line a spending category (text-only pass).",
    )
    parser.add_argument("--items-max-new-tokens", type=int, default=1536)
    parser.add_argument(
        "--orientation",
        choices=ORIENTATION_MODES,
        default="portrait",
        help=(
            "portrait applies EXIF orientation and turns landscape photos upright, "
            "trying 90 and 270 degrees and keeping the more plausible prediction; "
            "exif applies only EXIF orientation; none uses the file pixels as stored"
        ),
    )
    parser.add_argument(
        "--image-focus",
        choices=("none", "receipt"),
        default="none",
        help=(
            "receipt attempts to remove side background and concentrate visual "
            "pixels on the invoice; keeps the full image when uncertain"
        ),
    )
    parser.add_argument(
        "--prompt-version", choices=("legacy", "v2", "v3", "v4"), default="v2"
    )
    parser.add_argument(
        "--total-fallback", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument("--total-fallback-max-new-tokens", type=int, default=64)
    parser.add_argument("--total-fallback-min-agreement", type=int, default=2)
    parser.add_argument(
        "--iva-fallback", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument(
        "--iva-single-pass",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Request iva_rows during main extraction and sum them without a second inference.",
    )
    parser.add_argument("--iva-fallback-max-new-tokens", type=int, default=96)
    parser.add_argument("--iva-fallback-min-agreement", type=int, default=2)
    parser.add_argument(
        "--iva-fallback-strategy",
        choices=("fast", "consensus"),
        default="fast",
        help="fast uses one crop; consensus may inspect up to four crops",
    )
    parser.add_argument(
        "--nif-fallback", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument(
        "--iva-fallback-policy",
        choices=("invalid", "strict"),
        default="invalid",
        help="strict also checks nonempty VAT values without iva_rows.",
    )
    parser.add_argument("--nif-fallback-max-new-tokens", type=int, default=96)
    parser.add_argument("--nif-fallback-min-agreement", type=int, default=2)
    parser.add_argument(
        "--nif-single-valid",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "When a tax ID fails the checksum, accept a re-read that is the only "
            "valid reading (instead of requiring --nif-fallback-min-agreement)."
        ),
    )
    parser.add_argument(
        "--seller-header-fallback",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="One short pass on the invoice header when the seller tax ID is invalid.",
    )
    parser.add_argument("--seller-header-fallback-max-new-tokens", type=int, default=64)
    parser.add_argument("--seller-header-crop-ratio", type=float, default=0.45)
    parser.add_argument(
        "--invoice-fallback", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument("--invoice-fallback-max-new-tokens", type=int, default=64)
    parser.add_argument("--invoice-fallback-min-agreement", type=int, default=2)
    parser.add_argument(
        "--company-fallback", action=argparse.BooleanOptionalAction, default=False
    )
    parser.add_argument("--company-fallback-max-new-tokens", type=int, default=64)
    parser.add_argument("--company-fallback-min-agreement", type=int, default=2)
    parser.add_argument(
        "--company-fallback-policy",
        choices=("conservative", "aggressive"),
        default="conservative",
        help=(
            "conservative checks crops only for empty or clearly invalid values; "
            "aggressive also checks companies outside the training lexicon"
        ),
    )
    parser.add_argument("--fallback-batch-size", type=int, default=2)
    parser.add_argument(
        "--hybrid-profile",
        choices=("manual", "fast", "balanced"),
        default="manual",
        help=(
            "fast enables selective VAT/tax-ID validation; balanced adds "
            "strict VAT confirmation and conservative company fallback"
        ),
    )
    parser.add_argument(
        "--postprocess", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument(
        "--company-registry", type=Path, default=DEFAULT_COMPANY_REGISTRY
    )
    parser.add_argument(
        "--company-lexicon", type=Path, default=DEFAULT_COMPANY_LEXICON
    )
    parser.add_argument(
        "--company-aliases",
        type=Path,
        default=DEFAULT_COMPANY_ALIASES,
        help="Production aliases kept separate from the benchmark lexicon.",
    )
    return parser.parse_args()


@contextmanager
def temporary_processor_max_pixels(processor: Any, max_pixels: int | None):
    """Temporarily lower visual tokens for the primary pass."""

    image_processor = getattr(processor, "image_processor", None)
    if max_pixels is None or image_processor is None or not hasattr(
        image_processor, "max_pixels"
    ):
        yield
        return
    previous = image_processor.max_pixels
    image_processor.max_pixels = max_pixels
    try:
        yield
    finally:
        image_processor.max_pixels = previous


def visual_resolution_kwargs(processor: Any) -> dict[str, int]:
    """Pass the active pixel budget explicitly.

    The processor call reuses the budget it was loaded with and ignores later
    changes to ``image_processor.max_pixels``, so the value must be passed per call.
    """

    max_pixels = getattr(getattr(processor, "image_processor", None), "max_pixels", None)
    return {"max_pixels": max_pixels} if max_pixels else {}


def _linear_patch_embed_forward(self: Any, hidden_states: torch.Tensor) -> torch.Tensor:
    import torch

    weight = self.proj.weight
    hidden_states = hidden_states.reshape(-1, weight[0].numel()).to(dtype=weight.dtype)
    return torch.nn.functional.linear(
        hidden_states, weight.reshape(weight.shape[0], -1), self.proj.bias
    )


def use_linear_patch_embedding(model: Any) -> int:
    """Run the vision patch embedding as a matrix product instead of a Conv3d.

    The kernel equals the stride, so both are the same operation. On Windows,
    cuDNN runs this fp16 Conv3d in over a minute per image; the product takes
    milliseconds. Returns the number of patched modules.
    """

    import torch

    patched = 0
    for module in model.modules():
        proj = getattr(module, "proj", None)
        if (
            type(module).__name__.endswith("VisionPatchEmbed")
            and isinstance(proj, torch.nn.Conv3d)
            and tuple(proj.stride) == tuple(proj.kernel_size)
            and all(padding == 0 for padding in proj.padding)
            and proj.groups == 1
        ):
            module.forward = types.MethodType(_linear_patch_embed_forward, module)
            patched += 1
    return patched


def generate_text(
    model: Any,
    processor: Any,
    prompt: str,
    image: Image.Image,
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> str:
    """One greedy generation with ``image`` at most ``max_pixels`` (the processor's budget if None)."""

    if isinstance(model, LlamaServerModel):
        return model.generate(processor, prompt, image, max_new_tokens, max_pixels=max_pixels)
    import torch

    with temporary_processor_max_pixels(processor, max_pixels):
        inputs = processor(
            text=[prompt],
            images=[image],
            return_tensors="pt",
            truncation=True,
            **visual_resolution_kwargs(processor),
        ).to("cuda")
    with torch.inference_mode():
        generated = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            use_cache=True,
        )
    new_tokens = generated[:, inputs["input_ids"].shape[1] :]
    return processor.batch_decode(new_tokens, skip_special_tokens=True)[0]


def generate_text_only(model: Any, processor: Any, prompt: str, max_new_tokens: int) -> str:
    if isinstance(model, LlamaServerModel):
        return model.generate_text_only(prompt, max_new_tokens)
    import torch

    inputs = processor(text=[prompt], return_tensors="pt").to("cuda")
    with torch.inference_mode():
        generated = model.generate(
            **inputs, max_new_tokens=max_new_tokens, do_sample=False, use_cache=True
        )
    new_tokens = generated[:, inputs["input_ids"].shape[1] :]
    return processor.batch_decode(new_tokens, skip_special_tokens=True)[0]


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


def load_completed_prediction_ids(path: Path) -> set[str]:
    completed: set[str] = set()
    if not path.exists():
        return completed
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            sample_id = str(row["sample_id"])
            if "prediction" not in row:
                raise KeyError("prediction")
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ValueError(
                f"Invalid existing output at {path}:{line_number}; "
                "resuming would be unsafe."
            ) from exc
        if sample_id in completed:
            raise ValueError(f"sample_id duplicado no output existente: {sample_id}")
        completed.add(sample_id)
    return completed


def generate_text_batch(
    model: Any,
    processor: Any,
    prompt: str,
    images: list[Image.Image],
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> list[str]:
    """Generate the same focused prompt for several crops in one CUDA pass.

    On llama-server the crops go to its slots at the same time (at most
    MAX_CONCURRENT_REQUESTS); the answers keep the order of ``images``.
    """

    if len(images) == 1:
        return [generate_text(model, processor, prompt, images[0], max_new_tokens, max_pixels)]
    if isinstance(model, LlamaServerModel):
        workers = max(1, min(MAX_CONCURRENT_REQUESTS, len(images), model.slots))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(
                lambda image: generate_text(model, processor, prompt, image, max_new_tokens, max_pixels), images))
    import torch

    with temporary_processor_max_pixels(processor, max_pixels):
        inputs = processor(
            text=[prompt] * len(images),
            images=images,
            return_tensors="pt",
            padding=True,
            truncation=True,
            **visual_resolution_kwargs(processor),
        ).to("cuda")
    with torch.inference_mode():
        generated = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            use_cache=True,
        )
    new_tokens = generated[:, inputs["input_ids"].shape[1] :]
    return processor.batch_decode(new_tokens, skip_special_tokens=True)


def generate_crop_batch(
    model: Any,
    processor: Any,
    prompt: str,
    images: list[Image.Image],
    max_new_tokens: int,
    max_pixels: int | None = None,
) -> tuple[list[str], bool]:
    """Try a crop batch and fall back to sequential generation after CUDA OOM."""

    if isinstance(model, LlamaServerModel):
        return generate_text_batch(model, processor, prompt, images, max_new_tokens, max_pixels), len(images) > 1
    import torch

    try:
        return generate_text_batch(model, processor, prompt, images, max_new_tokens, max_pixels), len(images) > 1
    except torch.OutOfMemoryError:
        torch.cuda.empty_cache()
        return [
            generate_text(model, processor, prompt, image, max_new_tokens, max_pixels)
            for image in images
        ], False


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
        raw_outputs, batched = generate_crop_batch(
            model,
            processor,
            prompt,
            [crop for _, crop in chunk],
            max_new_tokens,
            max_pixels,
        )
        used_batch = used_batch or batched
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


def recover_total(
    model: Any,
    processor: Any,
    image: Image.Image,
    prompt: str,
    max_new_tokens: int,
    min_agreement: int,
    max_pixels: int | None = None,
) -> tuple[str | None, dict[str, Any]]:
    candidates: list[TotalCandidate] = []
    selected: str | None = None
    agreement = 0
    for crop_name, crop in total_crops(image):
        raw = generate_text(model, processor, prompt, crop, max_new_tokens, max_pixels)
        value = parse_json_output(raw)["total"]
        candidate = TotalCandidate(
            crop=crop_name,
            raw_output=raw,
            value=value,
            normalized=normalize_total(value),
        )
        candidates.append(candidate)
        selected, agreement = select_total_candidate(candidates, min_agreement)
        if selected is not None:
            break
    audit = {
        "candidates": [
            {
                "crop": candidate.crop,
                "value": candidate.value,
                "normalized": candidate.normalized,
                "raw_output": candidate.raw_output,
            }
            for candidate in candidates
        ],
        "selected": selected or "",
        "agreement": agreement,
        "min_agreement": min_agreement,
        "applied": selected is not None,
    }
    return selected, audit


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
            raw_outputs, batched = generate_crop_batch(
                model=model,
                processor=processor,
                prompt=prompts[role],
                images=[crops[name] for name in names],
                max_new_tokens=max_new_tokens,
                max_pixels=max_pixels,
            )
            batching_used[role] = batching_used.get(role, False) or batched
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

    if isinstance(model, LlamaServerModel) and len(roles) > 1:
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


def recover_seller_header_once(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int,
    crop_ratio: float = 0.45,
    max_pixels: int | None = None,
) -> dict[str, Any]:
    """Read seller identity once from a high-resolution header crop."""

    width, height = image.size
    crop = image.crop((0, 0, width, max(1, int(height * crop_ratio))))
    prompt = processor.apply_chat_template(
        seller_prompt_messages(), tokenize=False, add_generation_prompt=True
    )
    raw = generate_text(model, processor, prompt, crop, max_new_tokens, max_pixels)
    values = parse_json_output(raw)
    seller = normalize_nif(values.get("nif_seller", "")) or ""
    company = " ".join(str(values.get("company", "") or "").split())
    return {
        "selected": {"nif_seller": seller, "company": company},
        "crop_ratio": crop_ratio,
        "crop_size": list(crop.size),
        "raw_output": raw,
        "valid_seller": bool(seller),
    }


def recover_invoice_number(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int,
    min_agreement: int,
    batch_size: int = 2,
    max_pixels: int | None = None,
) -> tuple[str | None, dict[str, Any]]:
    crops = invoice_number_crops(image)
    prompt = processor.apply_chat_template(
        invoice_number_prompt_messages(), tokenize=False, add_generation_prompt=True
    )
    crop_names = tuple(crops)
    candidates: list[InvoiceNumberCandidate] = []
    selected: str | None = None
    agreement = 0
    used_batching = False
    for start in range(0, len(crop_names), batch_size):
        names = crop_names[start : start + batch_size]
        raw_outputs, batched = generate_crop_batch(
            model=model,
            processor=processor,
            prompt=prompt,
            images=[crops[name] for name in names],
            max_new_tokens=max_new_tokens,
            max_pixels=max_pixels,
        )
        used_batching = used_batching or batched
        for crop_name, raw in zip(names, raw_outputs):
            value = parse_invoice_number_output(raw)
            candidates.append(
                InvoiceNumberCandidate(
                    crop=crop_name,
                    raw_output=raw,
                    value=value,
                    normalized=normalize_invoice_number(value),
                )
            )
        selected, agreement = select_invoice_number_candidate(
            candidates, min_agreement
        )
        if selected is not None:
            break
    return selected, {
        "selected": selected or "",
        "agreement": agreement,
        "min_agreement": min_agreement,
        "batch_size": batch_size,
        "used_batching": used_batching,
        "applied": selected is not None,
        "candidates": [
            {
                "crop": candidate.crop,
                "value": candidate.value,
                "normalized": candidate.normalized,
                "raw_output": candidate.raw_output,
            }
            for candidate in candidates
        ],
    }


def recover_iva_amount(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int,
    min_agreement: int,
    batch_size: int = 2,
    strategy: str = "fast",
    max_pixels: int | None = None,
) -> tuple[str | None, dict[str, Any]]:
    crops = (
        {"summary": iva_fast_crop(image)}
        if strategy == "fast"
        else iva_crops(image)
    )
    prompt = processor.apply_chat_template(
        iva_prompt_messages(), tokenize=False, add_generation_prompt=True
    )
    if strategy not in {"fast", "consensus"}:
        raise ValueError("strategy must be fast or consensus")
    crop_names = tuple(crops)
    required_agreement = 1 if strategy == "fast" else min_agreement
    candidates: list[IvaCandidate] = []
    selected: str | None = None
    agreement = 0
    used_batching = False
    for start in range(0, len(crop_names), batch_size):
        names = crop_names[start : start + batch_size]
        raw_outputs, batched = generate_crop_batch(
            model=model,
            processor=processor,
            prompt=prompt,
            images=[crops[name] for name in names],
            max_new_tokens=max_new_tokens,
            max_pixels=max_pixels,
        )
        used_batching = used_batching or batched
        for crop_name, raw in zip(names, raw_outputs):
            components = parse_iva_components(raw, require_rows=strategy == "fast")
            candidates.append(
                IvaCandidate(
                    crop=crop_name,
                    raw_output=raw,
                    components=components,
                    total=sum_iva_components(components),
                )
            )
        selected, agreement = select_iva_candidate(candidates, required_agreement)
        if selected is not None:
            break
    return selected, {
        "selected": selected or "",
        "agreement": agreement,
        "min_agreement": required_agreement,
        "strategy": strategy,
        "batch_size": batch_size,
        "used_batching": used_batching,
        "candidates": [
            {
                "crop": candidate.crop,
                "components": list(candidate.components),
                "summed_total": candidate.total or "",
                "raw_output": candidate.raw_output,
            }
            for candidate in candidates
        ],
    }


def adapter_base_model(adapter: Path) -> str | None:
    """``base_model_name_or_path`` of a LoRA adapter folder (what peft's PeftConfig reads)."""

    try:
        config = json.loads((Path(adapter) / "adapter_config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = config.get("base_model_name_or_path") if isinstance(config, dict) else None
    return value if isinstance(value, str) and value else None


def load_runtime(
    adapter: Path | None,
    base_model: str,
    cache_dir: Path,
    min_pixels: int,
    max_pixels: int,
    precision: str = "4bit",
    backend: str = "transformers",
    server_url: str = DEFAULT_SERVER_URL,
) -> tuple[Any, Any]:
    if backend not in BACKENDS:
        raise ValueError(f"backend must be one of {BACKENDS}")
    if adapter:
        base_model = adapter_base_model(adapter) or base_model
    local_processor = bool(adapter and (adapter / "preprocessor_config.json").exists())
    if backend == "llama-server" and local_processor:
        # The chat template and resize rule only: no PyTorch, no transformers.
        processor = load_processor(adapter, min_pixels=min_pixels, max_pixels=max_pixels)
        return LlamaServerModel(server_url), processor
    import torch
    from transformers import AutoProcessor

    if backend == "transformers" and not torch.cuda.is_available():
        raise RuntimeError("Inference is configured for CUDA")
    processor = AutoProcessor.from_pretrained(
        adapter if local_processor else base_model,
        min_pixels=min_pixels,
        max_pixels=max_pixels,
        cache_dir=cache_dir,
    )
    if hasattr(processor, "tokenizer"):
        processor.tokenizer.padding_side = "left"
    if backend == "llama-server":
        return LlamaServerModel(server_url), processor
    from peft import PeftModel
    from transformers import BitsAndBytesConfig, Qwen3VLForConditionalGeneration

    if precision not in {"4bit", "fp16"}:
        raise ValueError("precision must be '4bit' or 'fp16'")
    model_options: dict[str, Any] = {}
    if precision == "4bit":
        model_options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.float16,
        )
    model = Qwen3VLForConditionalGeneration.from_pretrained(
        base_model,
        dtype=torch.float16,
        device_map={"": 0},
        attn_implementation="sdpa",
        low_cpu_mem_usage=True,
        cache_dir=cache_dir,
        **model_options,
    )
    if adapter:
        model = PeftModel.from_pretrained(model, adapter)
    if not use_linear_patch_embedding(model):
        raise RuntimeError("Vision patch embedding not found; check the transformers version")
    model.eval()
    model.generation_config.temperature = None
    model.generation_config.top_p = None
    model.generation_config.top_k = None
    return model, processor


def predict_invoice_image(
    model: Any,
    processor: Any,
    image: Image.Image,
    max_new_tokens: int = 512,
    total_fallback: bool = True,
    total_fallback_max_new_tokens: int = 64,
    total_fallback_min_agreement: int = 2,
    iva_fallback: bool = False,
    iva_single_pass: bool = False,
    iva_fallback_max_new_tokens: int = 96,
    iva_fallback_min_agreement: int = 2,
    iva_fallback_strategy: str = "fast",
    nif_fallback: bool = False,
    nif_fallback_max_new_tokens: int = 96,
    nif_fallback_min_agreement: int = 2,
    nif_single_valid: bool = True,
    seller_header_fallback: bool = False,
    seller_header_fallback_max_new_tokens: int = 64,
    seller_header_crop_ratio: float = 0.45,
    invoice_fallback: bool = False,
    invoice_fallback_max_new_tokens: int = 64,
    invoice_fallback_min_agreement: int = 2,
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
    hybrid_profile: str = "manual",
    iva_fallback_policy: str = "invalid",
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

    if total_fallback_min_agreement < 1:
        raise ValueError("total_fallback_min_agreement must be at least 1")
    if iva_fallback_min_agreement < 1:
        raise ValueError("iva_fallback_min_agreement must be at least 1")
    if iva_fallback_strategy not in {"fast", "consensus"}:
        raise ValueError("iva_fallback_strategy must be fast or consensus")
    if iva_fallback_policy not in {"invalid", "strict"}:
        raise ValueError("iva_fallback_policy must be invalid or strict")
    if nif_fallback_min_agreement < 1:
        raise ValueError("nif_fallback_min_agreement must be at least 1")
    if seller_header_fallback_max_new_tokens < 16:
        raise ValueError("seller_header_fallback_max_new_tokens must be at least 16")
    if not 0.30 <= seller_header_crop_ratio <= 0.80:
        raise ValueError("seller_header_crop_ratio must be between 0.30 and 0.80")
    if invoice_fallback_min_agreement < 1:
        raise ValueError("invoice_fallback_min_agreement must be at least 1")
    if company_fallback_min_agreement < 1:
        raise ValueError("company_fallback_min_agreement must be at least 1")
    if company_fallback_policy not in {"conservative", "aggressive"}:
        raise ValueError("company_fallback_policy must be conservative or aggressive")
    if fallback_batch_size < 1:
        raise ValueError("fallback_batch_size must be at least 1")
    if hybrid_profile not in {"manual", "fast", "balanced"}:
        raise ValueError("hybrid_profile must be manual, fast, or balanced")
    if hybrid_profile in {"fast", "balanced"}:
        iva_single_pass = True
        iva_fallback = True
        nif_fallback = True
        postprocess = True
    if hybrid_profile == "balanced":
        iva_fallback_policy = "strict"
        company_fallback = True
        company_fallback_policy = "conservative"
    # The existing crop prompts and NIF checksum logic are Portugal-specific.
    # Keep the international path to one pass until multilingual fallbacks exist.
    international_fallbacks_suppressed = prompt_version == "v4"
    if international_fallbacks_suppressed:
        iva_fallback = False
        nif_fallback = False
        seller_header_fallback = False
        invoice_fallback = False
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
        "iva_fallback_seconds": 0.0,
        "seller_header_fallback_seconds": 0.0,
    }
    prediction = parse_json_output(
        raw, extra_fields=("currency",) if prompt_version == "v4" else ()
    )
    if prompt_version == "v4":
        prediction["currency"] = normalize_currency(
            prediction["currency"], amount_text=prediction["total"]
        )
    original_total = prediction["total"]
    invalid_reason = total_invalid_reason(original_total)
    total_audit: dict[str, Any] = {
        "triggered": False,
        "reason": invalid_reason or "",
        "original": original_total,
        "normalized_original": normalize_total(original_total) or "",
        "applied": False,
    }
    if invalid_reason is None:
        prediction["total"] = normalize_total(original_total) or original_total
    elif total_fallback:
        total_prompt = processor.apply_chat_template(
            total_prompt_messages(), tokenize=False, add_generation_prompt=True
        )
        selected, recovery_audit = recover_total(
            model=model,
            processor=processor,
            image=working_image,
            prompt=total_prompt,
            max_new_tokens=total_fallback_max_new_tokens,
            min_agreement=total_fallback_min_agreement,
            max_pixels=fallback_max_pixels,
        )
        total_audit = {
            "triggered": True,
            "reason": invalid_reason,
            "original": original_total,
            "normalized_original": "",
            **recovery_audit,
        }
        if selected is not None:
            prediction["total"] = selected

    original_iva = prediction["iva_amount"]
    normalized_iva = normalize_iva_component(original_iva, allow_negative=True)
    single_pass_components = (
        parse_iva_components(raw, require_rows=True) if iva_single_pass else ()
    )
    single_pass_iva = sum_iva_components(single_pass_components)
    iva_reasons = iva_confidence_reasons(
        original_iva,
        single_pass_components,
        policy=iva_fallback_policy,
    )
    single_pass_audit: dict[str, Any] = {
        "enabled": iva_single_pass,
        "valid": single_pass_iva is not None,
        "components": list(single_pass_components),
        "selected": single_pass_iva or "",
        "reasons": iva_reasons,
        "applied": False,
    }
    iva_audit: dict[str, Any] = {
        "triggered": False,
        "original": original_iva,
        "normalized_original": (
            format_iva_amount(normalized_iva) if normalized_iva is not None else ""
        ),
        "applied": False,
    }
    if normalized_iva is not None:
        prediction["iva_amount"] = format_iva_amount(normalized_iva)
    if single_pass_iva is not None and "probably_incomplete_iva_rows" not in iva_reasons:
        single_pass_audit["applied"] = single_pass_iva != prediction["iva_amount"]
        prediction["iva_amount"] = single_pass_iva
    iva_should_fallback = iva_fallback and (
        not iva_single_pass or bool(iva_reasons)
    )
    if iva_should_fallback:
        iva_fallback_started = time.perf_counter()
        selected_iva, recovery_audit = recover_iva_amount(
            model=model,
            processor=processor,
            image=working_image,
            max_new_tokens=iva_fallback_max_new_tokens,
            min_agreement=iva_fallback_min_agreement,
            batch_size=fallback_batch_size,
            strategy=iva_fallback_strategy,
            max_pixels=fallback_max_pixels,
        )
        timings["iva_fallback_seconds"] = (
            time.perf_counter() - iva_fallback_started
        )
        applied = bool(selected_iva and selected_iva != prediction["iva_amount"])
        iva_audit = {
            "triggered": True,
            "original": original_iva,
            "normalized_original": (
                format_iva_amount(normalized_iva) if normalized_iva is not None else ""
            ),
            "reasons": iva_reasons,
            **recovery_audit,
            "applied": applied,
        }
        if selected_iva is not None:
            prediction["iva_amount"] = selected_iva

    # "Consumidor Final" or 999999990 in the buyer field names no buyer: clear
    # it before deciding on re-reads, which would otherwise chase a tax ID
    # that is not printed.
    buyer_placeholder = ""
    if not international_fallbacks_suppressed and is_consumer_final_buyer(prediction["nif_buyer"]):
        buyer_placeholder, prediction["nif_buyer"] = prediction["nif_buyer"], ""
    initial_nifs = {
        "seller": prediction["nif_seller"],
        "buyer": prediction["nif_buyer"],
    }
    initial_nif_reasons = nif_confidence_reasons(
        initial_nifs["seller"],
        initial_nifs["buyer"],
        prediction.get("company", ""),
        company_registry=registry,
        company_lexicon=lexicon,
    )
    seller_header_audit: dict[str, Any] = {
        "triggered": False,
        "reasons": initial_nif_reasons,
        "original": {
            "company": prediction.get("company", ""),
            "nif_seller": initial_nifs["seller"],
        },
        "applied": False,
        "changes": {},
    }
    seller_header_reasons = {
        "missing_seller",
        "invalid_seller",
        "seller_company_conflict",
    }
    if seller_header_fallback and seller_header_reasons.intersection(initial_nif_reasons):
        seller_header_started = time.perf_counter()
        recovery = recover_seller_header_once(
            model=model,
            processor=processor,
            image=working_image,
            max_new_tokens=seller_header_fallback_max_new_tokens,
            crop_ratio=seller_header_crop_ratio,
            max_pixels=fallback_max_pixels,
        )
        timings["seller_header_fallback_seconds"] = (
            time.perf_counter() - seller_header_started
        )
        changes: dict[str, dict[str, str]] = {}
        selected_seller = recovery["selected"]["nif_seller"]
        selected_company = recovery["selected"]["company"]
        if selected_seller:
            if selected_seller != normalize_nif(initial_nifs["seller"]):
                changes["nif_seller"] = {
                    "from": initial_nifs["seller"],
                    "to": selected_seller,
                }
                prediction["nif_seller"] = selected_seller
            if selected_company and selected_company != prediction.get("company", ""):
                changes["company"] = {
                    "from": prediction.get("company", ""),
                    "to": selected_company,
                }
                prediction["company"] = selected_company
        seller_header_audit = {
            "triggered": True,
            "reasons": initial_nif_reasons,
            "original": {
                "company": seller_header_audit["original"]["company"],
                "nif_seller": initial_nifs["seller"],
            },
            **recovery,
            "applied": bool(changes),
            "changes": changes,
        }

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
            if any(reason in nif_reasons for reason in ("dual_nif", "duplicate_nif")):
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
                    and not any(reason in nif_reasons for reason in ("dual_nif", "duplicate_nif"))
                ),
                exclude={
                    "seller": normalize_nif(original_nifs["buyer"]) or "",
                    "buyer": normalize_nif(original_nifs["seller"]) or "",
                },
                max_pixels=fallback_max_pixels,
            )
        selected_nifs = recovery["selected"]
        changes: dict[str, dict[str, str]] = {}
        pair_required = (
            "dual_nif" in nif_reasons
            or "duplicate_nif" in nif_reasons
            or possible_role_swap
        )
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
    invoice_reason = invoice_number_invalid_reason(original_invoice_number)
    invoice_audit: dict[str, Any] = {
        "triggered": False,
        "reason": invoice_reason or "",
        "original": original_invoice_number,
        "normalized_original": normalize_invoice_number(original_invoice_number) or "",
        "applied": False,
    }
    if invoice_reason is None:
        prediction["invoice_number"] = (
            normalize_invoice_number(original_invoice_number) or original_invoice_number
        )
    elif invoice_fallback:
        selected_invoice, recovery_audit = recover_invoice_number(
            model=model,
            processor=processor,
            image=working_image,
            max_new_tokens=invoice_fallback_max_new_tokens,
            min_agreement=invoice_fallback_min_agreement,
            batch_size=fallback_batch_size,
            max_pixels=fallback_max_pixels,
        )
        invoice_audit = {
            "triggered": True,
            "reason": invoice_reason,
            "original": original_invoice_number,
            "normalized_original": "",
            **recovery_audit,
        }
        if selected_invoice is not None:
            prediction["invoice_number"] = selected_invoice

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
    fallback_triggered = any(
        audit.get("triggered")
        for audit in (
            total_audit,
            iva_audit,
            seller_header_audit,
            nif_audit,
            invoice_audit,
            company_audit,
        )
    )
    resolution_audit["escalated"] = bool(
        resolution_audit["adaptive"] and fallback_triggered
    )
    return {
        "prediction": prediction,
        "raw_output": raw,
        "total_fallback": total_audit,
        "iva_single_pass": single_pass_audit,
        "iva_fallback": iva_audit,
        "seller_header_fallback": seller_header_audit,
        "nif_fallback": nif_audit,
        "invoice_fallback": invoice_audit,
        "company_fallback": company_audit,
        "postprocessing": postprocessing_audit,
        "preprocessing": preprocessing_audit,
        "resolution": resolution_audit,
        "hybrid_profile": hybrid_profile,
        "international_fallbacks_suppressed": international_fallbacks_suppressed,
        # The main answer stopped at max_new_tokens: fields after the cut are empty.
        "truncated": hit_token_limit(raw),
        "primary_reused": primary_raw is not None,
        "timings": timings,
    }


def main() -> None:
    import torch
    from tqdm.auto import tqdm

    args = parse_args()
    if args.backend == "transformers" and not torch.cuda.is_available():
        raise RuntimeError("Inference is configured for CUDA")
    if args.total_fallback_min_agreement < 1:
        raise ValueError("--total-fallback-min-agreement must be at least 1")
    if args.total_fallback_max_new_tokens < 16:
        raise ValueError("--total-fallback-max-new-tokens must be at least 16")
    if args.iva_fallback_min_agreement < 1:
        raise ValueError("--iva-fallback-min-agreement must be at least 1")
    if args.iva_fallback_max_new_tokens < 16:
        raise ValueError("--iva-fallback-max-new-tokens must be at least 16")
    if args.nif_fallback_min_agreement < 1:
        raise ValueError("--nif-fallback-min-agreement must be at least 1")
    if args.nif_fallback_max_new_tokens < 32:
        raise ValueError("--nif-fallback-max-new-tokens must be at least 32")
    if args.seller_header_fallback_max_new_tokens < 16:
        raise ValueError("--seller-header-fallback-max-new-tokens must be at least 16")
    if not 0.30 <= args.seller_header_crop_ratio <= 0.80:
        raise ValueError("--seller-header-crop-ratio must be between 0.30 and 0.80")
    if args.invoice_fallback_min_agreement < 1:
        raise ValueError("--invoice-fallback-min-agreement must be at least 1")
    if args.invoice_fallback_max_new_tokens < 16:
        raise ValueError("--invoice-fallback-max-new-tokens must be at least 16")
    if args.company_fallback_min_agreement < 1:
        raise ValueError("--company-fallback-min-agreement must be at least 1")
    if args.company_fallback_max_new_tokens < 16:
        raise ValueError("--company-fallback-max-new-tokens must be at least 16")
    if args.fallback_batch_size < 1:
        raise ValueError("--fallback-batch-size must be at least 1")
    fallback_max_pixels = args.fallback_max_pixels or args.max_pixels
    fallback_resolution(args.max_pixels, fallback_max_pixels)
    company_registry = (
        load_company_registry(args.company_registry)
        if args.postprocess or args.hybrid_profile != "manual"
        else {}
    )
    company_lexicon = load_company_lexicon(
        args.company_lexicon, aliases_path=args.company_aliases
    )
    model, processor = load_runtime(
        adapter=args.adapter,
        base_model=args.base_model,
        cache_dir=args.cache_dir,
        min_pixels=args.min_pixels,
        max_pixels=fallback_max_pixels,
        precision=args.precision,
        backend=args.backend,
        server_url=args.llama_server_url,
    )
    if isinstance(model, LlamaServerModel):
        print(f"llama-server at {model.url} serving {model.model_path}", flush=True)
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    rows = load_metadata(args.metadata)
    if args.sample_id:
        requested = set(args.sample_id)
        rows = [row for row in rows if row["sample_id"] in requested]
        found = {row["sample_id"] for row in rows}
        missing = sorted(requested - found)
        if missing:
            raise ValueError(f"sample_id inexistente no metadata: {missing}")
    if args.limit is not None:
        rows = rows[: args.limit]
    completed_ids = load_completed_prediction_ids(args.output) if args.resume else set()
    if completed_ids:
        known_ids = {row["sample_id"] for row in rows}
        unknown_completed = sorted(completed_ids - known_ids)
        if unknown_completed:
            raise ValueError(
                "The existing output contains IDs outside the selected metadata: "
                f"{unknown_completed[:5]}"
            )
        rows = [row for row in rows if row["sample_id"] not in completed_ids]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    fallback_triggered = 0
    fallback_applied = 0
    iva_fallback_triggered = 0
    iva_fallback_applied = 0
    nif_fallback_triggered = 0
    nif_fallback_applied = 0
    seller_header_fallback_triggered = 0
    seller_header_fallback_applied = 0
    invoice_fallback_triggered = 0
    invoice_fallback_applied = 0
    company_fallback_triggered = 0
    company_fallback_applied = 0
    postprocessing_applied = 0
    output_mode = "a" if args.resume and args.output.exists() else "w"
    with args.output.open(output_mode, encoding="utf-8", newline="\n") as handle:
        for row in tqdm(rows, desc="qwen predict"):
            with Image.open(row["image_path"]) as image_handle:
                candidates = orientation_candidates(image_handle, args.orientation)
            result = predict_with_orientation(
                predict_invoice_image,
                candidates,
                model=model,
                processor=processor,
                max_new_tokens=args.max_new_tokens,
                total_fallback=args.total_fallback,
                total_fallback_max_new_tokens=args.total_fallback_max_new_tokens,
                total_fallback_min_agreement=args.total_fallback_min_agreement,
                iva_fallback=args.iva_fallback,
                iva_single_pass=args.iva_single_pass,
                iva_fallback_max_new_tokens=args.iva_fallback_max_new_tokens,
                iva_fallback_min_agreement=args.iva_fallback_min_agreement,
                iva_fallback_strategy=args.iva_fallback_strategy,
                nif_fallback=args.nif_fallback,
                nif_fallback_max_new_tokens=args.nif_fallback_max_new_tokens,
                nif_fallback_min_agreement=args.nif_fallback_min_agreement,
                nif_single_valid=args.nif_single_valid,
                seller_header_fallback=args.seller_header_fallback,
                seller_header_fallback_max_new_tokens=args.seller_header_fallback_max_new_tokens,
                seller_header_crop_ratio=args.seller_header_crop_ratio,
                invoice_fallback=args.invoice_fallback,
                invoice_fallback_max_new_tokens=args.invoice_fallback_max_new_tokens,
                invoice_fallback_min_agreement=args.invoice_fallback_min_agreement,
                company_fallback=args.company_fallback,
                company_fallback_max_new_tokens=args.company_fallback_max_new_tokens,
                company_fallback_min_agreement=args.company_fallback_min_agreement,
                company_fallback_policy=args.company_fallback_policy,
                fallback_batch_size=args.fallback_batch_size,
                postprocess=args.postprocess,
                company_registry=company_registry,
                company_lexicon=company_lexicon,
                prompt_version=args.prompt_version,
                image_focus=args.image_focus,
                hybrid_profile=args.hybrid_profile,
                iva_fallback_policy=args.iva_fallback_policy,
                primary_max_pixels=args.max_pixels,
                fallback_max_pixels=fallback_max_pixels,
            )
            if args.extract_items:
                rotation = result["orientation"]["rotation_ccw"]
                upright = dict(candidates)[rotation]
                result["items"] = extract_items(
                    model,
                    processor,
                    prepare_invoice_image(upright, args.image_focus)[0],
                    total=result["prediction"].get("total", ""),
                    company=result["prediction"].get("company", ""),
                    categorize=args.categorize_items,
                    max_new_tokens=args.items_max_new_tokens,
                    max_pixels=args.max_pixels,
                )
            if result["total_fallback"]["triggered"]:
                fallback_triggered += 1
            if result["total_fallback"]["applied"]:
                fallback_applied += 1
            if result["iva_fallback"]["triggered"]:
                iva_fallback_triggered += 1
            if result["iva_fallback"]["applied"]:
                iva_fallback_applied += 1
            if result["nif_fallback"]["triggered"]:
                nif_fallback_triggered += 1
            if result["nif_fallback"]["applied"]:
                nif_fallback_applied += 1
            if result["seller_header_fallback"]["triggered"]:
                seller_header_fallback_triggered += 1
            if result["seller_header_fallback"]["applied"]:
                seller_header_fallback_applied += 1
            if result["invoice_fallback"]["triggered"]:
                invoice_fallback_triggered += 1
            if result["invoice_fallback"]["applied"]:
                invoice_fallback_applied += 1
            if result["company_fallback"]["triggered"]:
                company_fallback_triggered += 1
            if result["company_fallback"]["applied"]:
                company_fallback_applied += 1
            if result["postprocessing"]["applied"]:
                postprocessing_applied += 1
            handle.write(
                json.dumps(
                    {
                        "sample_id": row["sample_id"],
                        **result,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            handle.flush()
    print(
        json.dumps(
            {
                "records": len(rows),
                "resumed_from_records": len(completed_ids),
                "total_records_in_output": len(completed_ids) + len(rows),
                "seconds": time.time() - started,
                "peak_cuda_memory_bytes": (
                    torch.cuda.max_memory_allocated() if torch.cuda.is_available() else 0
                ),
                "backend": args.backend,
                "llama_server_model": getattr(model, "model_path", None),
                "fields": [*FIELDS, *(["currency"] if args.prompt_version == "v4" else [])],
                "total_fallback_enabled": args.total_fallback,
                "total_fallback_triggered": fallback_triggered,
                "total_fallback_applied": fallback_applied,
                "iva_fallback_enabled": args.prompt_version != "v4" and (
                    args.iva_fallback or args.hybrid_profile in {"fast", "balanced"}
                ),
                "iva_single_pass_enabled": args.iva_single_pass
                or args.hybrid_profile in {"fast", "balanced"},
                "iva_fallback_strategy": args.iva_fallback_strategy,
                "iva_fallback_policy": args.iva_fallback_policy,
                "iva_fallback_triggered": iva_fallback_triggered,
                "iva_fallback_applied": iva_fallback_applied,
                "nif_fallback_enabled": args.prompt_version != "v4" and (
                    args.nif_fallback or args.hybrid_profile in {"fast", "balanced"}
                ),
                "nif_fallback_triggered": nif_fallback_triggered,
                "nif_fallback_applied": nif_fallback_applied,
                "seller_header_fallback_enabled": args.prompt_version != "v4"
                and args.seller_header_fallback,
                "seller_header_fallback_triggered": seller_header_fallback_triggered,
                "seller_header_fallback_applied": seller_header_fallback_applied,
                "seller_header_crop_ratio": args.seller_header_crop_ratio,
                "invoice_fallback_enabled": args.prompt_version != "v4"
                and args.invoice_fallback,
                "invoice_fallback_triggered": invoice_fallback_triggered,
                "invoice_fallback_applied": invoice_fallback_applied,
                "company_fallback_enabled": args.prompt_version != "v4" and (
                    args.company_fallback or args.hybrid_profile == "balanced"
                ),
                "company_fallback_policy": args.company_fallback_policy,
                "company_fallback_triggered": company_fallback_triggered,
                "company_fallback_applied": company_fallback_applied,
                "fallback_batch_size": args.fallback_batch_size,
                "postprocessing_enabled": args.postprocess,
                "postprocessing_applied": postprocessing_applied,
                "prompt_version": args.prompt_version,
                "image_focus": args.image_focus,
                "hybrid_profile": args.hybrid_profile,
                "primary_max_pixels": args.max_pixels,
                "fallback_max_pixels": fallback_max_pixels,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
