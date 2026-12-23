"""Modules 2 (PDF extraction), 5 (image preprocessing) and 6 (OCR): every page becomes positioned text lines
plus axis-aligned line segments.

* Digital PDFs: PyMuPDF text layer (no OCR) and vector drawing lines; pdfplumber's edges if PyMuPDF finds none.
* Scanned PDF pages and images: OpenCV preprocessing (grayscale, deskew, contrast), ruling-line detection, and
  OCR with word boxes (tesseract by default; PaddleOCR when installed, see adapters.py).
"""
from __future__ import annotations

import re
import io
from dataclasses import dataclass, field
from typing import Optional

from ..classification.extract import merge_stacked_times, text_layer_usable


@dataclass
class TextLine:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float = 0.0  # font size (PDF) or line height (OCR)
    rotated: bool = False
    conf: float = 1.0  # 1.0 for digital text, OCR confidence otherwise

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Segment:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def vertical(self) -> bool:
        return abs(self.x1 - self.x0) < abs(self.y1 - self.y0)


@dataclass
class PageInput:
    number: int
    width: float
    height: float
    lines: list[TextLine]
    segments: list[Segment]
    source: str  # "pdf-text" | "ocr"
    warnings: list[str] = field(default_factory=list)
    image: object = None  # the preprocessed image of an OCR page (for targeted re-reading)


# ------------------------------------------------------------------ digital PDF

def _pdf_segments(page) -> list[Segment]:
    out = []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.x - b.x) < 1.2 or abs(a.y - b.y) < 1.2:
                    out.append(Segment(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)))
            elif it[0] == "re":
                r = it[1]
                if r.width < 2 or r.height < 2:  # a thin filled rectangle drawn as a rule
                    out.append(Segment(r.x0, r.y0, r.x1, r.y1))
                else:
                    out += [Segment(r.x0, r.y0, r.x1, r.y0), Segment(r.x0, r.y1, r.x1, r.y1),
                            Segment(r.x0, r.y0, r.x0, r.y1), Segment(r.x1, r.y0, r.x1, r.y1)]
    return out


def _pdfplumber_segments(data: bytes, index: int) -> list[Segment]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        page = pdf.pages[index]
        return [Segment(e["x0"], e["top"], e["x1"], e["bottom"]) for e in page.edges
                if abs(e["x1"] - e["x0"]) < 1.5 or abs(e["bottom"] - e["top"]) < 1.5]


def pdf_page(doc, data: bytes, index: int) -> Optional[PageInput]:
    """A digital PDF page, or None when the page has no usable text layer (then it is OCR'd)."""
    page = doc.load_page(index)
    lines: list[TextLine] = []
    for block in page.get_text("dict")["blocks"]:
        for ln in block.get("lines", []):
            text = " ".join(" ".join(s["text"] for s in ln["spans"]).split())
            if not text:
                continue
            x0, y0, x1, y1 = ln["bbox"]
            lines.append(TextLine(text, x0, y0, x1, y1, size=max(s["size"] for s in ln["spans"]),
                                  rotated=tuple(ln["dir"]) != (1.0, 0.0)))
    if not text_layer_usable(page, [t.text for t in lines]):
        return None
    lines = merge_stacked_times(lines)
    segments = _pdf_segments(page)
    warnings = []
    if len(segments) < 8:
        segments = _pdfplumber_segments(data, index)
        warnings.append("vector lines read with pdfplumber")
    return PageInput(index + 1, page.rect.width, page.rect.height, lines, segments, "pdf-text", warnings)


def render_pdf_page(doc, index: int, dpi: int = 200):
    from PIL import Image

    pix = doc.load_page(index).get_pixmap(dpi=dpi)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


# ------------------------------------------------------------------ images: preprocessing + OCR

def preprocess(img):
    """Grayscale, EXIF orientation, scale to a useful OCR resolution, deskew small rotations, contrast."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(img).convert("L")
    img = _upright(img)
    longest = max(img.size)
    if longest < 1600:
        f = 2200 / longest
        img = img.resize((int(img.width * f), int(img.height * f)), Image.BICUBIC)
    elif longest > 4000:
        f = 3500 / longest
        img = img.resize((int(img.width * f), int(img.height * f)), Image.BICUBIC)
    a = np.array(img)
    # deskew from the dominant long horizontal lines (table rules)
    edges = cv2.Canny(a, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=200, minLineLength=a.shape[1] // 3, maxLineGap=10)
    angle, angles = 0.0, []
    if lines is not None:
        angles = [np.degrees(np.arctan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4)]
        angles = [x for x in angles if abs(x) < 10]
        if angles:
            angle = float(np.median(angles))
    if lines is None or not angles:
        angle = _projection_angle(a)
    if abs(angle) > 0.15:
        h, w = a.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        a = cv2.warpAffine(a, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    a = cv2.normalize(a, None, 0, 255, cv2.NORM_MINMAX)
    return Image.fromarray(a), angle


def _projection_angle(a, limit: float = 4.0, step: float = 0.1) -> float:
    """Skew of a page whose rules are too broken (blur, tilt, noise) for the Hough step: the angle at which the
    row profile of the dark pixels is sharpest (text lines and table rules line up)."""
    import cv2
    import numpy as np

    small = cv2.resize(a, (1000, max(1, a.shape[0] * 1000 // a.shape[1])), interpolation=cv2.INTER_AREA)
    bw = cv2.adaptiveThreshold(small, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    h, w = bw.shape
    best, best_score = 0.0, -1.0
    for ang in np.arange(-limit, limit + step / 2, step):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), float(ang), 1.0)
        r = cv2.warpAffine(bw, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        prof = r.sum(axis=1).astype(np.float64)
        score = float(np.square(np.diff(prof)).sum())
        if score > best_score:
            best, best_score = float(ang), score
    return round(best, 2)


def _upright(img):
    """Turns a photo taken sideways or upside down upright: the orientation in which OCR reads the most real
    words wins (same rule as the document classifier)."""
    from PIL import Image

    from ..classification.extract import _ocr_tokens, _readable_words

    probe = img if max(img.size) <= 1800 else img.resize((img.width * 1800 // max(img.size), img.height * 1800 // max(img.size)))
    best_angle, best = 0, _readable_words(_ocr_tokens(probe)[0])
    for angle in (90, 270, 180):
        if angle == 180 and best >= 15:
            break
        score = _readable_words(_ocr_tokens(probe.rotate(angle, expand=True, resample=Image.BICUBIC))[0])
        if score >= 15 and score > best * 1.5:
            best_angle, best = angle, score
    return img.rotate(best_angle, expand=True, resample=Image.BICUBIC) if best_angle else img


def image_segments(img) -> list[Segment]:
    """Ruling lines of a table image: morphological opening with long horizontal / vertical kernels."""
    import cv2
    import numpy as np

    a = np.array(img)
    bw = cv2.adaptiveThreshold(a, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    h, w = bw.shape
    out: list[Segment] = []
    for horizontal in (True, False):
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(w // 40, 15), 1) if horizontal else (1, max(h // 40, 15)))
        m = cv2.morphologyEx(bw, cv2.MORPH_OPEN, k)
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        n, _, st, _ = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            x, y, ww, hh, _ = st[i]
            if horizontal and ww > w * 0.04:
                out.append(Segment(float(x), float(y + hh / 2), float(x + ww), float(y + hh / 2)))
            elif not horizontal and hh > h * 0.04:
                out.append(Segment(float(x + ww / 2), float(y), float(x + ww / 2), float(y + hh)))
    return out


_WORDLIKE = re.compile(r"^[A-Za-z][A-Za-z0-9.()]*(?:-[A-Za-z0-9.()]+)+$|^[A-Za-z]{4,}$")


def _tesseract_lines(img, psm: int = 11, words_only: bool = False) -> list[TextLine]:
    """OCR text lines (or single words) with pixel boxes and mean confidence."""
    import pytesseract

    d = pytesseract.image_to_data(img, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
    groups: dict[tuple, list[int]] = {}
    for i, word in enumerate(d["text"]):
        try:
            conf = float(d["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        # tesseract gives hyphenated course names such as "Fahm-e-Quran-I" confidence 0 although they are read
        # correctly: a low-confidence token is kept when it is clearly word-shaped (it keeps its low confidence).
        if word.strip() and (conf >= 30 or (conf >= 0 and _WORDLIKE.match(word.strip()))):
            key = (i,) if words_only else (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            groups.setdefault(key, []).append(i)
    out = []
    for idx in groups.values():
        idx.sort(key=lambda i: d["left"][i])
        x0 = min(d["left"][i] for i in idx)
        y0 = min(d["top"][i] for i in idx)
        x1 = max(d["left"][i] + d["width"][i] for i in idx)
        y1 = max(d["top"][i] + d["height"][i] for i in idx)
        conf = sum(float(d["conf"][i]) for i in idx) / len(idx) / 100
        text = _ocr_fix(" ".join(d["text"][i] for i in idx))
        if text:
            out.append(TextLine(text, x0, y0, x1, y1, size=float(y1 - y0), conf=conf))
    return out


def _ocr_fix(text: str) -> str:
    """Tesseract reads a capital I (roman numeral) as '|' and picks up table rules as '|': a lone '|' is never
    timetable content, so it becomes 'I' between words and is dropped at the ends."""
    words = text.split()
    while words and set(words[0]) <= set("|!"):
        words.pop(0)
    while words and set(words[-1]) <= set("|!"):
        words.pop()
    out = []
    for i, w in enumerate(words):
        if w == "|":  # a roman numeral before "Lab" / "(2Hrs)" etc.; otherwise a table rule read as text
            nxt = words[i + 1] if i + 1 < len(words) else ""
            if nxt.lower().startswith(("lab", "-lab", "(")):
                out.append("I")
            continue
        out.append(w)
    return " ".join(out)


def _split_by_rules(lines: list[TextLine], segments: list[Segment]) -> list[TextLine]:
    """OCR sometimes joins words across a table rule into one line; split such lines at vertical rules."""
    verticals = [s for s in segments if s.vertical]
    out = []
    for ln in lines:
        cuts = sorted(s.x0 for s in verticals if ln.x0 + 4 < s.x0 < ln.x1 - 4 and s.y0 <= ln.cy <= s.y1)
        if not cuts:
            out.append(ln)
            continue
        words = ln.text.split()
        width = (ln.x1 - ln.x0) / max(len(ln.text), 1)
        pos, parts = ln.x0, [[]]
        bounds = [ln.x0]
        for w in words:
            wx = pos + width * len(w) / 2
            if cuts and wx > cuts[0]:
                while cuts and wx > cuts[0]:
                    bounds.append(cuts.pop(0))
                parts.append([])
            parts[-1].append(w)
            pos += width * (len(w) + 1)
        bounds.append(ln.x1)
        for i, p in enumerate(x for x in parts):
            if p:
                out.append(TextLine(" ".join(p), bounds[i], ln.y0, bounds[i + 1], ln.y1, ln.size, False, ln.conf))
    return out


def ocr_page(img, number: int, engine: str = "tesseract") -> PageInput:
    """Module 5 + 6 for one image (photo, screenshot or rendered scan)."""
    from PIL import Image

    from ..classification.extract import _unrotate  # same coordinate mapping the classifier uses
    from ..classification.extract import Token
    from ..classification.indicators import weekday_of
    from .adapters import paddle_lines

    g, angle = preprocess(img)
    warnings = [f"deskewed by {angle:.2f}°"] if abs(angle) > 0.15 else []
    lines = paddle_lines(g) if engine == "paddle" else None
    if lines is None:
        lines = _tesseract_lines(g)
        if engine == "paddle":
            warnings.append("PaddleOCR is not available; tesseract was used")
    segments = image_segments(g)
    lines = merge_stacked_times(_split_by_rules(lines, segments))
    # vertical day labels: read the page turned both ways and map the words back
    W, H = g.size
    for angle_r in (90, 270):
        for t in _tesseract_lines(g.rotate(angle_r, expand=True, resample=Image.BICUBIC), words_only=True):
            word = t.text.strip("|.,:;")
            if weekday_of(word, True):
                tok = _unrotate(Token(word, t.x0, t.y0, t.x1, t.y1), angle_r, W, H)
                lines.append(TextLine(tok.text, tok.x0, tok.y0, tok.x1, tok.y1, size=t.size, rotated=True,
                                      conf=t.conf))
    return PageInput(number, float(W), float(H), lines, segments, "ocr", warnings, image=g)


def ocr_region_lines(img, box: tuple[float, float, float, float], scale: float = 1.0) -> list[str]:
    """Re-reads one region (e.g. a large heading tesseract skipped on the full page)."""
    from PIL import Image

    region = img.crop(tuple(int(v) for v in box))
    if scale != 1.0:
        region = region.resize((max(1, int(region.width * scale)), max(1, int(region.height * scale))), Image.BICUBIC)
    return [t.text for t in _tesseract_lines(region, psm=6)]
