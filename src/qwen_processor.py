"""The parts of the Qwen3-VL processor the llama-server path needs, without PyTorch.

llama-server only needs two things from the Hugging Face processor: the
prompt (its chat template rendered to text) and the size the image is
resized to. Loading ``transformers`` for that imports PyTorch, about 10 s on
every start. ``load_processor`` reads the same files from the processor
folder and does both with jinja2 and arithmetic:

- ``apply_chat_template`` renders the folder's chat template the way
  ``transformers`` does (``ProcessorMixin.apply_chat_template`` with
  ``tokenize=False``: the same jinja2 sandbox, options and helpers, and the
  tokenizer's special tokens as variables). The prompts the model was
  fine-tuned on come out byte for byte the same.
- ``image_processor.output_size`` is Qwen's ``smart_resize``: both sides
  rounded to a multiple of patch_size x merge_size (32), the area kept within
  [min_pixels, max_pixels]. It is the size the Hugging Face image processor
  resizes to, without resizing anything.

tests/test_qwen_processor.py checks both against ``transformers`` when the
models are on this computer.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


def smart_resize(height: int, width: int, factor: int, min_pixels: int, max_pixels: int) -> tuple[int, int]:
    """Qwen2-VL's resize rule (transformers' ``qwen2_vl.image_processing_qwen2_vl.smart_resize``).

    Returns ``(height, width)``: each a multiple of ``factor``, the area in
    ``[min_pixels, max_pixels]``, the aspect ratio kept as closely as possible.
    """

    if max(height, width) / min(height, width) > 200:
        raise ValueError(
            f"absolute aspect ratio must be smaller than 200, got {max(height, width) / min(height, width)}"
        )
    h_bar = round(height / factor) * factor
    w_bar = round(width / factor) * factor
    if h_bar * w_bar > max_pixels:
        beta = math.sqrt((height * width) / max_pixels)
        h_bar = max(factor, math.floor(height / beta / factor) * factor)
        w_bar = max(factor, math.floor(width / beta / factor) * factor)
    elif h_bar * w_bar < min_pixels:
        beta = math.sqrt(min_pixels / (height * width))
        h_bar = math.ceil(height * beta / factor) * factor
        w_bar = math.ceil(width * beta / factor) * factor
    return h_bar, w_bar


@dataclass(frozen=True)
class ImageSizer:
    """The resize rule of a Qwen2-VL/Qwen3-VL image processor (no pixels touched)."""

    patch_size: int = 16
    merge_size: int = 2
    min_pixels: int = 56 * 56
    max_pixels: int = 28 * 28 * 1280

    def output_size(self, size: tuple[int, int], max_pixels: int | None = None) -> tuple[int, int]:
        """``(width, height)`` of an image after the processor's resize."""

        width, height = size
        resized_height, resized_width = smart_resize(
            height, width, self.patch_size * self.merge_size, self.min_pixels, max_pixels or self.max_pixels
        )
        return resized_width, resized_height


def image_sizer(image_processor: Any) -> ImageSizer:
    """The resize rule of a ``transformers`` image processor or of an ``ImageSizer``."""

    if isinstance(image_processor, ImageSizer):
        return image_processor
    size = getattr(image_processor, "size", None) or {}
    return ImageSizer(
        patch_size=int(image_processor.patch_size),
        merge_size=int(getattr(image_processor, "merge_size", 2)),
        min_pixels=int(getattr(image_processor, "min_pixels", None) or size["shortest_edge"]),
        max_pixels=int(getattr(image_processor, "max_pixels", None) or size["longest_edge"]),
    )


class ChatProcessor:
    """``apply_chat_template`` and the image size, as the llama-server path uses a processor."""

    def __init__(self, chat_template: str, special_tokens: dict[str, Any], image_processor: ImageSizer):
        self.chat_template = chat_template
        self.special_tokens = special_tokens
        self.image_processor = image_processor
        self._template = _compile(chat_template)

    def apply_chat_template(
        self,
        conversation: list[dict[str, Any]],
        tokenize: bool = False,
        add_generation_prompt: bool = False,
        **kwargs: Any,
    ) -> str:
        if tokenize:
            raise ValueError("ChatProcessor renders text only (tokenize=False)")
        return self._template.render(
            messages=conversation, tools=None, documents=None,
            add_generation_prompt=add_generation_prompt, **kwargs, **self.special_tokens,
        )


def _compile(chat_template: str) -> Any:
    """The template compiled as ``transformers.utils.chat_template_utils._compile_jinja_template`` does."""

    import jinja2
    import jinja2.ext
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    def raise_exception(message: str) -> None:
        raise jinja2.exceptions.TemplateError(message)

    def tojson(x: Any, ensure_ascii: bool = False, indent: Any = None, separators: Any = None,
               sort_keys: bool = False) -> str:
        return json.dumps(x, ensure_ascii=ensure_ascii, indent=indent, separators=separators, sort_keys=sort_keys)

    def strftime_now(format: str) -> str:
        return datetime.now().strftime(format)

    environment = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True,
                                                extensions=[jinja2.ext.loopcontrols])
    environment.filters["tojson"] = tojson
    environment.globals["raise_exception"] = raise_exception
    environment.globals["strftime_now"] = strftime_now
    return environment.from_string(chat_template)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}


def _special_tokens(folder: Path) -> dict[str, Any]:
    """The tokenizer's ``special_tokens_map``: token names to their text."""

    tokens: dict[str, Any] = {}
    sources = (_read_json(folder / "tokenizer_config.json"), _read_json(folder / "special_tokens_map.json"))
    for source in sources:
        for key in ("bos_token", "eos_token", "unk_token", "sep_token", "pad_token", "cls_token", "mask_token"):
            value = source.get(key)
            if isinstance(value, dict):
                value = value.get("content")
            if isinstance(value, str):
                tokens[key] = value
        extra = source.get("additional_special_tokens")
        if isinstance(extra, list):
            tokens["additional_special_tokens"] = [
                item.get("content") if isinstance(item, dict) else item for item in extra
            ]
    return tokens


def _chat_template(folder: Path) -> str:
    jinja_file = folder / "chat_template.jinja"
    if jinja_file.is_file():
        return jinja_file.read_text(encoding="utf-8")
    template = _read_json(folder / "chat_template.json").get("chat_template")
    if template is None:
        template = _read_json(folder / "tokenizer_config.json").get("chat_template")
    if isinstance(template, list):  # named templates
        template = next((item.get("template") for item in template if item.get("name") == "default"), None)
    if not isinstance(template, str):
        raise FileNotFoundError(f"No chat template in {folder}")
    return template


def load_processor(folder: str | Path, *, min_pixels: int | None = None, max_pixels: int | None = None) -> ChatProcessor:
    """The chat template and resize rule from a processor folder (as saved by ``transformers``).

    ``min_pixels``/``max_pixels`` override the folder's values, as the same
    arguments to ``AutoProcessor.from_pretrained`` do.
    """

    folder = Path(folder)
    config = _read_json(folder / "preprocessor_config.json")
    if not config:
        raise FileNotFoundError(f"No preprocessor_config.json in {folder}")
    size = config.get("size") or {}
    sizer = ImageSizer(
        patch_size=int(config.get("patch_size", 16)),
        merge_size=int(config.get("merge_size", 2)),
        min_pixels=int(min_pixels or config.get("min_pixels") or size.get("shortest_edge") or 56 * 56),
        max_pixels=int(max_pixels or config.get("max_pixels") or size.get("longest_edge") or 28 * 28 * 1280),
    )
    return ChatProcessor(_chat_template(folder), _special_tokens(folder), sizer)
