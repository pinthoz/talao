"""Conservative image preprocessing for photographed invoices and receipts."""

from __future__ import annotations

from typing import Any

import numpy as np
from PIL import Image


VALID_IMAGE_FOCUS_MODES = ("none", "receipt")


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return half-open contiguous true runs."""

    if mask.ndim != 1:
        raise ValueError("mask must have one dimension")
    padded = np.pad(mask.astype(np.int8), (1, 1))
    transitions = np.diff(padded)
    starts = np.flatnonzero(transitions == 1)
    ends = np.flatnonzero(transitions == -1)
    return [(int(start), int(end)) for start, end in zip(starts, ends)]


def _merge_close_runs(
    runs: list[tuple[int, int]], max_gap: int
) -> list[tuple[int, int]]:
    if not runs:
        return []
    merged = [runs[0]]
    for start, end in runs[1:]:
        previous_start, previous_end = merged[-1]
        if start - previous_end <= max_gap:
            merged[-1] = (previous_start, end)
        else:
            merged.append((start, end))
    return merged


def focus_receipt(image: Image.Image) -> tuple[Image.Image, dict[str, Any]]:
    """Crop side background when a central paper strip can be detected safely.

    Only the horizontal axis is cropped. That preserves every vertical receipt
    section, including QR codes and footer information, while spending the
    model's visual token budget on the document instead of the surroundings.
    """

    original = image if image.mode == "RGB" else image.convert("RGB")
    original_width, original_height = original.size
    base_audit: dict[str, Any] = {
        "mode": "receipt",
        "applied": False,
        "original_size": [original_width, original_height],
        "output_size": [original_width, original_height],
        "bounds": [0, 0, original_width, original_height],
        "paper_width_fraction": 1.0,
        "confidence": 0.0,
        "reason": "",
    }
    if original_width < 160 or original_height < 160:
        base_audit["reason"] = "image_too_small"
        return original, base_audit

    analysis = original.copy()
    analysis.thumbnail((512, 768), Image.Resampling.BILINEAR)
    pixels = np.asarray(analysis, dtype=np.float32)
    luminance = pixels.mean(axis=2)
    chroma = pixels.max(axis=2) - pixels.min(axis=2)

    # Thermal paper is normally bright and relatively neutral. The generous
    # chroma limit keeps yellowed or colour-cast receipts detectable.
    probable_paper = (luminance >= 100.0) & (chroma <= 105.0)
    column_score = probable_paper.mean(axis=0)
    smoothing_width = max(5, analysis.width // 32)
    kernel = np.ones(smoothing_width, dtype=np.float32) / smoothing_width
    smoothed = np.convolve(column_score, kernel, mode="same")
    threshold = max(0.30, float(np.quantile(smoothed, 0.65)) * 0.72)

    raw_runs = _runs(smoothed >= threshold)
    candidate_runs = _merge_close_runs(raw_runs, max(2, analysis.width // 50))
    minimum_width = max(24, round(analysis.width * 0.20))
    candidate_runs = [
        (start, end)
        for start, end in candidate_runs
        if end - start >= minimum_width
    ]
    if not candidate_runs:
        base_audit["reason"] = "paper_not_detected"
        return original, base_audit

    center = analysis.width / 2.0

    def candidate_quality(run: tuple[int, int]) -> float:
        start, end = run
        width_fraction = (end - start) / analysis.width
        mean_score = float(smoothed[start:end].mean())
        run_center = (start + end) / 2.0
        center_factor = max(0.0, 1.0 - abs(run_center - center) / center)
        return mean_score * (0.65 + 0.35 * center_factor) * np.sqrt(width_fraction)

    start, end = max(candidate_runs, key=candidate_quality)
    width_fraction = (end - start) / analysis.width
    inside_score = float(smoothed[start:end].mean())
    outside_parts = [smoothed[:start], smoothed[end:]]
    outside_values = np.concatenate([part for part in outside_parts if part.size])
    outside_score = float(outside_values.mean()) if outside_values.size else inside_score
    contrast = max(0.0, inside_score - outside_score)
    run_center = (start + end) / 2.0
    center_factor = max(0.0, 1.0 - abs(run_center - center) / center)
    confidence = min(
        1.0,
        0.50 * inside_score + 0.30 * min(1.0, contrast * 4.0) + 0.20 * center_factor,
    )

    base_audit.update(
        {
            "paper_width_fraction": round(width_fraction, 4),
            "confidence": round(confidence, 4),
            "analysis": {
                "threshold": round(threshold, 4),
                "inside_score": round(inside_score, 4),
                "outside_score": round(outside_score, 4),
            },
        }
    )
    if width_fraction < 0.25:
        base_audit["reason"] = "candidate_too_narrow"
        return original, base_audit
    if width_fraction > 0.92:
        base_audit["reason"] = "crop_would_be_negligible"
        return original, base_audit
    if confidence < 0.50:
        base_audit["reason"] = "low_confidence"
        return original, base_audit

    padding = max(2, round(analysis.width * 0.018))
    start = max(0, start - padding)
    end = min(analysis.width, end + padding)
    scale = original_width / analysis.width
    left = max(0, int(np.floor(start * scale)))
    right = min(original_width, int(np.ceil(end * scale)))
    if right - left < original_width * 0.25:
        base_audit["reason"] = "scaled_candidate_too_narrow"
        return original, base_audit

    focused = original.crop((left, 0, right, original_height))
    base_audit.update(
        {
            "applied": True,
            "output_size": [focused.width, focused.height],
            "bounds": [left, 0, right, original_height],
            "reason": "paper_strip_detected",
        }
    )
    return focused, base_audit


def prepare_invoice_image(
    image: Image.Image, mode: str = "none"
) -> tuple[Image.Image, dict[str, Any]]:
    """Apply the requested preprocessing mode and return an audit record."""

    normalized_mode = mode.strip().lower()
    if normalized_mode not in VALID_IMAGE_FOCUS_MODES:
        raise ValueError(
            f"image focus desconhecido: {mode!r}; use {VALID_IMAGE_FOCUS_MODES}"
        )
    # Callers never draw on the result, so an RGB image is used as it is (no copy).
    converted = image if image.mode == "RGB" else image.convert("RGB")
    if normalized_mode == "receipt":
        return focus_receipt(converted)
    width, height = converted.size
    return converted, {
        "mode": "none",
        "applied": False,
        "original_size": [width, height],
        "output_size": [width, height],
        "bounds": [0, 0, width, height],
        "paper_width_fraction": 1.0,
        "confidence": 1.0,
        "reason": "disabled",
    }
