"""Optional model-based components. They are used only when installed AND their model weights are available
locally; otherwise the pipeline uses its built-in equivalents (tesseract OCR, rule/grid geometry).

* PaddleOCR / PP-StructureV3 (OCR for scans and photos):     pip install paddlepaddle paddleocr
* Table Transformer (table structure on images):              pip install transformers torch timm
* Vision-language model (e.g. Qwen-VL) for low-confidence cells: set VLM_ENDPOINT to an OpenAI-compatible
  server that hosts the model. It may only CONFIRM text the pipeline already read from the document; it is
  never allowed to add a value that is not printed.

STATUS: none of these could be exercised in the build environment (the model hosts were not reachable and there
is no GPU); they are wired with graceful fallbacks and are NOT covered by the test results.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Optional

from .sources import TextLine

log = logging.getLogger("smart_timetable.extraction")


@lru_cache(maxsize=1)
def _paddle():
    try:
        from paddleocr import PaddleOCR  # type: ignore
    except Exception:
        return None
    try:
        return PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
    except Exception as e:  # models not downloadable / not present
        log.warning("PaddleOCR installed but not usable: %s", e)
        return None


def paddle_available() -> bool:
    return _paddle() is not None


def paddle_lines(img) -> Optional[list[TextLine]]:
    """OCR lines from PaddleOCR, or None when PaddleOCR is not usable (the caller falls back to tesseract)."""
    ocr = _paddle()
    if ocr is None:
        return None
    import numpy as np

    try:
        result = ocr.ocr(np.array(img.convert("RGB")), cls=True)
    except Exception as e:
        log.warning("PaddleOCR failed: %s", e)
        return None
    out = []
    for box, (text, conf) in (result[0] or []):
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append(TextLine(" ".join(text.split()), min(xs), min(ys), max(xs), max(ys), size=max(ys) - min(ys),
                            conf=float(conf)))
    return out


def table_transformer_available() -> bool:
    import importlib.util

    if importlib.util.find_spec("transformers") is None:
        return False
    return bool(os.environ.get("TABLE_TRANSFORMER_MODEL"))  # a local model directory


def vlm_endpoint() -> Optional[str]:
    return os.environ.get("VLM_ENDPOINT") or None


def available() -> dict[str, bool]:
    return {"paddleocr": paddle_available(), "table_transformer": table_transformer_available(),
            "vlm": vlm_endpoint() is not None}
