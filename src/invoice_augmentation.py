"""Realistic, label-preserving augmentations for invoice images."""

from __future__ import annotations

import io
import random
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter


@dataclass(frozen=True)
class AugmentationProfile:
    orientation_probability: float
    max_skew_degrees: float
    geometry_probability: float
    perspective_probability: float
    photometric_probability: float
    blur_probability: float
    noise_probability: float
    jpeg_probability: float
    shadow_probability: float


PROFILES = {
    "text_safe": AugmentationProfile(0.02, 1.5, 0.30, 0.04, 0.45, 0.0, 0.0, 0.0, 0.04),
    # Small-text OCR profile: no 90-degree rotations and only mild geometry,
    # but realistic blur/noise/JPEG artefacts that preserve every label.
    "ocr_safe": AugmentationProfile(0.0, 1.2, 0.25, 0.03, 0.40, 0.12, 0.10, 0.18, 0.05),
    "light": AugmentationProfile(0.04, 2.0, 0.45, 0.08, 0.55, 0.12, 0.15, 0.20, 0.08),
    "medium": AugmentationProfile(0.15, 4.0, 0.65, 0.18, 0.75, 0.25, 0.30, 0.40, 0.18),
    "strong": AugmentationProfile(0.30, 7.0, 0.85, 0.32, 0.90, 0.40, 0.50, 0.60, 0.30),
}


def _chance(rng: random.Random, probability: float) -> bool:
    return rng.random() < probability


def _perspective(image: Image.Image, rng: random.Random, strength: float) -> Image.Image:
    width, height = image.size
    dx = width * strength
    dy = height * strength
    quad = (
        rng.uniform(0, dx),
        rng.uniform(0, dy),
        rng.uniform(0, dx),
        height - rng.uniform(0, dy),
        width - rng.uniform(0, dx),
        height - rng.uniform(0, dy),
        width - rng.uniform(0, dx),
        rng.uniform(0, dy),
    )
    return image.transform(
        image.size,
        Image.Transform.QUAD,
        quad,
        resample=Image.Resampling.BICUBIC,
        fillcolor=(255, 255, 255),
    )


def _shadow(image: Image.Image, rng: random.Random) -> Image.Image:
    width, height = image.size
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    if rng.random() < 0.5:
        edge = rng.choice(("left", "right"))
        shadow_width = rng.uniform(0.15, 0.45) * width
        if edge == "left":
            polygon = [(0, 0), (shadow_width, 0), (shadow_width * 0.55, height), (0, height)]
        else:
            polygon = [
                (width - shadow_width, 0),
                (width, 0),
                (width, height),
                (width - shadow_width * 0.55, height),
            ]
    else:
        start = rng.uniform(0.15, 0.65) * height
        polygon = [(0, start), (width, start * 0.85), (width, height), (0, height)]
    draw.polygon(polygon, fill=(0, 0, 0, rng.randint(18, 55)))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=max(4, min(width, height) // 80)))
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


class InvoiceAugmenter:
    def __init__(self, profile: str = "medium", probability: float = 0.85) -> None:
        if profile not in PROFILES:
            raise ValueError(f"Perfil desconhecido: {profile}. Use {sorted(PROFILES)}")
        if not 0.0 <= probability <= 1.0:
            raise ValueError("augmentation probability must be between 0 and 1")
        self.profile_name = profile
        self.profile = PROFILES[profile]
        self.probability = probability

    def __call__(self, image: Image.Image) -> Image.Image:
        augmented, _ = self.augment(image)
        return augmented

    def augment(
        self, image: Image.Image, rng: random.Random | None = None
    ) -> tuple[Image.Image, list[str]]:
        rng = rng or random
        result = image.convert("RGB")
        operations: list[str] = []
        if not _chance(rng, self.probability):
            return result, operations

        profile = self.profile
        if _chance(rng, profile.orientation_probability):
            angle = rng.choice((90, 270))
            result = result.rotate(angle, expand=True, fillcolor=(255, 255, 255))
            operations.append(f"orientation={angle}")

        if _chance(rng, profile.geometry_probability):
            angle = rng.uniform(-profile.max_skew_degrees, profile.max_skew_degrees)
            result = result.rotate(
                angle,
                resample=Image.Resampling.BICUBIC,
                expand=False,
                fillcolor=(255, 255, 255),
            )
            operations.append(f"skew={angle:.1f}")

        if _chance(rng, profile.perspective_probability):
            strength = rng.uniform(0.008, 0.025 if self.profile_name != "strong" else 0.04)
            result = _perspective(result, rng, strength)
            operations.append(f"perspective={strength:.3f}")

        if _chance(rng, profile.photometric_probability):
            brightness = rng.uniform(0.78, 1.22)
            contrast = rng.uniform(0.75, 1.28)
            result = ImageEnhance.Brightness(result).enhance(brightness)
            result = ImageEnhance.Contrast(result).enhance(contrast)
            operations.append(f"light={brightness:.2f}/{contrast:.2f}")

        if _chance(rng, profile.shadow_probability):
            result = _shadow(result, rng)
            operations.append("shadow")

        if _chance(rng, profile.blur_probability):
            radius = rng.uniform(0.25, 1.1 if self.profile_name != "strong" else 1.6)
            result = result.filter(ImageFilter.GaussianBlur(radius=radius))
            operations.append(f"blur={radius:.2f}")

        if _chance(rng, profile.noise_probability):
            alpha = rng.uniform(0.012, 0.045 if self.profile_name != "strong" else 0.07)
            noise = Image.effect_noise(result.size, rng.uniform(4.0, 14.0)).convert("RGB")
            result = Image.blend(result, noise, alpha)
            operations.append(f"noise={alpha:.3f}")

        if _chance(rng, profile.jpeg_probability):
            quality = rng.randint(50 if self.profile_name == "strong" else 62, 91)
            buffer = io.BytesIO()
            result.save(buffer, format="JPEG", quality=quality, optimize=False)
            buffer.seek(0)
            with Image.open(buffer) as compressed:
                result = compressed.convert("RGB").copy()
            operations.append(f"jpeg={quality}")

        return result, operations
