"""Upright turn of a document photo from PaddleOCR's orientation classifier.

PP-LCNet_x1_0_doc_ori (Apache-2.0, about 7 MB, ONNX) sorts a document image
into 0, 90, 180 or 270 degrees in a few tens of milliseconds on the CPU, with
no call to the invoice model. On the 77 manual photos of the training repo it
found every landscape turn and never turned an upright photo. Preprocessing
follows the model's inference.yml: shorter side to 256, centre crop 224,
ImageNet normalisation.

Download (pinned revision, about 7 MB):

    from huggingface_hub import hf_hub_download
    hf_hub_download("PaddlePaddle/PP-LCNet_x1_0_doc_ori_onnx", "inference.onnx",
                    revision="7330ab7039123e46af2dc03154b9969aa412c61d",
                    local_dir="models/orientation/PP-LCNet_x1_0_doc_ori_onnx")
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = (Path(os.environ.get("TALAO_MODELS", ROOT / "models"))
                 / "orientation/PP-LCNet_x1_0_doc_ori_onnx/inference.onnx")
MODEL_REVISION = "7330ab7039123e46af2dc03154b9969aa412c61d"
LABELS = (0, 90, 180, 270)
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class DocOrientationClassifier:
    """``predict(image)`` returns the counter-clockwise turn that makes it upright."""

    def __init__(self, model_path: Path = DEFAULT_MODEL, *, channel_order: str = "RGB",
                 crop: str = "center", label_turns_ccw: bool = False):
        import onnxruntime

        if not Path(model_path).is_file():
            raise FileNotFoundError(f"Orientation model missing: {model_path} (see this module's docstring)")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        options.log_severity_level = 3  # the exported graph has harmless unused initialisers
        self.session = onnxruntime.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.model_path = Path(model_path)
        self.channel_order = channel_order
        self.crop = crop
        # True: label k means the photo is turned k degrees counter-clockwise, so
        # it needs k clockwise (360 - k counter-clockwise) to stand upright.
        self.label_turns_ccw = label_turns_ccw

    def describe(self) -> dict[str, Any]:
        return {"model": self.model_path.name, "revision": MODEL_REVISION, "channel_order": self.channel_order,
                "crop": self.crop, "label_turns_ccw": self.label_turns_ccw}

    def _tensor(self, image: Image.Image) -> np.ndarray:
        image = image.convert("RGB")
        if self.crop == "center":
            width, height = image.size
            scale = 256 / min(width, height)
            image = image.resize((max(224, round(width * scale)), max(224, round(height * scale))), Image.BILINEAR)
            left, top = (image.width - 224) // 2, (image.height - 224) // 2
            image = image.crop((left, top, left + 224, top + 224))
        else:  # the whole page squeezed to 224 x 224
            image = image.resize((224, 224), Image.BILINEAR)
        array = np.asarray(image, dtype=np.float32) / 255.0
        if self.channel_order == "BGR":  # PaddleOCR reads images with OpenCV
            array = array[..., ::-1]
        array = (array - MEAN) / STD  # per channel position, as NormalizeImage does
        return np.ascontiguousarray(array.transpose(2, 0, 1)[None], dtype=np.float32)

    def probabilities(self, image: Image.Image) -> np.ndarray:
        output = self.session.run(None, {self.input_name: self._tensor(image)})[0][0]
        output = np.asarray(output, dtype=np.float64)
        if output.min() < 0 or abs(output.sum() - 1) > 1e-3:  # logits, not probabilities
            output = np.exp(output - output.max())
            output /= output.sum()
        return output

    def upright_turn(self, image: Image.Image, flip_confidence: float = 0.9) -> dict[str, Any]:
        """The counter-clockwise turn to apply, under the policy the evaluation supports.

        A landscape photo (after EXIF) gets 90 or 270, whichever the classifier
        rates higher; it was right on every turned photo, while on upright
        photos it sometimes answered 270. A portrait photo is turned only when
        the classifier is confident it is upside down (180), which it never
        said of an upright photo.
        """
        probabilities = self.probabilities(image)
        by_label = dict(zip(LABELS, probabilities))
        if image.width > image.height:
            turn = 90 if by_label[90] >= by_label[270] else 270
            confidence = by_label[turn] / max(1e-9, by_label[90] + by_label[270])
        elif by_label[180] >= flip_confidence:
            turn, confidence = 180, by_label[180]
        else:
            turn, confidence = 0, 1 - by_label[180]
        return {"rotation_ccw": turn, "confidence": float(confidence),
                "probabilities": {str(k): float(p) for k, p in by_label.items()}}

    def predict(self, image: Image.Image) -> dict[str, Any]:
        probabilities = self.probabilities(image)
        index = int(probabilities.argmax())
        label = LABELS[index]
        correction = (360 - label) % 360 if self.label_turns_ccw else label
        return {"label": label, "correction_ccw": correction, "confidence": float(probabilities[index]),
                "probabilities": {str(k): float(p) for k, p in zip(LABELS, probabilities)}}
