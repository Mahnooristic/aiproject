"""Pipeline steps 2 (deep integrity: the document really opens) and 3 (text extraction).

Every format becomes the same structure: pages of positioned text tokens. PDF tokens are text lines with
their bounding boxes, spreadsheet tokens are cells at (column, row), image tokens are OCR lines. Table
detection then works the same way for all formats.
"""
from __future__ import annotations

import csv
import io
import re
import shutil
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from typing import Any, Optional

from .filecheck import FileRejected
from .indicators import _T, SINGLE_TIME, TIME_RANGE, parse_time_range, weekday_of

MAX_PDF_PAGES = 120  # longer documents (books) are judged on their first pages
MAX_OCR_PAGES = 5  # scanned PDF pages that are OCR'd
MAX_SHEETS = 10
MAX_ROWS = 2000
MAX_COLS = 60
MAX_IMAGE_PIXELS = 60_000_000  # decompression-bomb guard


@dataclass
class Token:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Page:
    number: int
    text: str
    tokens: list[Token]
    width: float
    height: float
    source: str  # "text" | "ocr" | "cells"
    v_lines: int = 0  # drawn / detected vertical grid lines
    h_lines: int = 0
    extra_text: str = ""  # OCR of rotated labels (indicators only, no positions)
    name: Optional[str] = None  # sheet name


@dataclass
class Document:
    kind: str  # pdf | xls | xlsx | csv | jpeg | png
    pages: list[Page] = field(default_factory=list)
    page_count: int = 0
    title: Optional[str] = None
    producer: Optional[str] = None
    ocr_used: bool = False
    ocr_available: bool = True
    warnings: list[str] = field(default_factory=list)
    numeric_cells: int = 0
    total_cells: int = 0

    @property
    def text(self) -> str:
        return "\n".join(p.text + ("\n" + p.extra_text if p.extra_text else "") for p in self.pages)


def ocr_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("pytesseract") is not None and shutil.which("tesseract") is not None


# ------------------------------------------------------------------ step 2: open (deep integrity)

def open_document(kind: str, data: bytes) -> Any:
    """Opens the document with the library that will read it. Raises FileRejected when it cannot."""
    damaged = FileRejected("corrupt_file", "The file is damaged and cannot be opened.", 422)
    if kind == "pdf":
        import pymupdf

        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception:
            raise damaged from None
        if doc.needs_pass or doc.is_encrypted:
            raise FileRejected("encrypted_file", "This PDF is password-protected. Share an unprotected copy.", 422)
        if doc.page_count < 1:
            raise damaged
        try:
            doc.load_page(0).get_text()
        except Exception:
            raise damaged from None
        return doc
    if kind == "xlsx":
        from openpyxl import load_workbook

        try:
            return load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise damaged from None
    if kind == "xls":
        import xlrd

        try:
            return xlrd.open_workbook(file_contents=data, on_demand=True)
        except Exception:
            raise damaged from None
    if kind == "csv":
        return _decode_text(data)
    if kind in ("jpeg", "png"):
        from PIL import Image, ImageOps

        Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
            img = ImageOps.exif_transpose(img)
        except Image.DecompressionBombError:
            raise FileRejected("corrupt_file", "The image is too large to process.", 422) from None
        except Exception:
            raise damaged from None
        if min(img.size) < 32:
            raise FileRejected("corrupt_file", "The image is too small to contain a timetable.", 422)
        return img
    raise FileRejected("unsupported_file_type", "This file type is not supported.", 415)


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ------------------------------------------------------------------ step 3: extract

def extract(kind: str, opened: Any, *, use_ocr: bool = True) -> Document:
    doc = Document(kind=kind, ocr_available=use_ocr and ocr_available())
    if kind == "pdf":
        _extract_pdf(opened, doc)
    elif kind == "xlsx":
        _extract_xlsx(opened, doc)
    elif kind == "xls":
        _extract_xls(opened, doc)
    elif kind == "csv":
        _extract_csv(opened, doc)
    else:
        _extract_image(opened, doc)
    return doc


def _segments(page) -> tuple[int, int]:
    v = h = 0
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 1.2 and abs(p1.y - p2.y) > 3:
                    v += 1
                elif abs(p1.y - p2.y) < 1.2 and abs(p1.x - p2.x) > 3:
                    h += 1
            elif it[0] == "re":  # rectangles drawn as cell borders
                r = it[1]
                if r.width > 3 and r.height > 3:
                    v += 2
                    h += 2
    return v, h


_FRAG = re.compile(rf"(?:-|–|—|to)?\s*{_T}\s*(?:-|–|—|to)?", re.I)


def merge_stacked_times(lines: list) -> list:
    """Narrow header cells wrap a time range over two or three lines ("8:30 -" / "10:00", "8:30 AM" / "to" /
    "10:00 AM"). Each such stack is joined into one line, so a range is found however it was wrapped. Works on
    anything with text, x0, y0, x1, y1. Plain times without a dash are joined only when exactly two are stacked: a
    longer run is a column of start times."""
    words = ("-", "–", "—", "to")
    frags = [ln for ln in lines if _FRAG.fullmatch(ln.text.strip()) or ln.text.strip().lower() in words]
    if len(frags) < 2:
        return lines
    stacks: list[list] = []
    for ln in sorted(frags, key=lambda t: (t.y0, t.x0)):
        h = max(ln.y1 - ln.y0, 1)
        home = next((s for s in stacks if abs(s[-1].cx - ln.cx) < 1.5 * h and -0.5 * h < ln.y0 - s[-1].y1 < 0.8 * h
                     and ln.cy > s[-1].cy), None)
        home.append(ln) if home is not None else stacks.append([ln])
    drop, joined = set(), []
    for s in stacks:
        text = " ".join(ln.text.strip() for ln in s)
        times = SINGLE_TIME.findall(text)
        if len(s) < 2 or len(times) != 2:
            continue
        if not TIME_RANGE.search(text):
            text = f"{times[0]} - {times[1]}"
        m = TIME_RANGE.search(text)
        if not m or parse_time_range(m.group(1), m.group(2)) is None:
            continue
        drop |= {id(ln) for ln in s}
        joined.append(replace(s[0], text=text, x0=min(t.x0 for t in s), x1=max(t.x1 for t in s), y1=s[-1].y1))
    return [ln for ln in lines if id(ln) not in drop] + joined if joined else lines


def text_layer_usable(page, lines: list[str]) -> bool:
    """Whether the text layer of a PDF page is the page's content. It is not when the page is a scan or photo (at
    most a scanner app's footer such as "Scanned with CamScanner"), when letters are drawn as outlines, or when the
    font has no character map and the text is unreadable symbols. Such pages are read with OCR."""
    text = " ".join(lines)
    solid = [c for c in text if not c.isspace()]
    readable = sum(1 for c in solid if c.isalnum() and ord(c) < 0xE000)  # above: private-use glyph codes
    if readable < 25 or readable < 0.4 * len(solid):
        return False
    if readable < 400 and not any(weekday_of(w, True) for w in text.split()):
        area = abs(page.rect.width * page.rect.height) or 1
        covered = max((_area(i["bbox"]) for i in page.get_image_info()), default=0)
        return covered < 0.6 * area
    return True


def _area(b) -> float:
    return abs((b[2] - b[0]) * (b[3] - b[1]))


def has_ink(page) -> bool:
    """The page shows something OCR could read (an image or drawings); a blank page does not."""
    return bool(page.get_images() or page.get_drawings())


def _extract_pdf(pdf, doc: Document) -> None:
    meta = pdf.metadata or {}
    doc.page_count = pdf.page_count
    doc.producer = meta.get("producer") or None
    doc.title = meta.get("title") or None
    ocr_done = 0
    for i in range(min(pdf.page_count, MAX_PDF_PAGES)):
        page = pdf.load_page(i)
        tokens: list[Token] = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                text = " ".join(s["text"] for s in line["spans"]).strip()
                if text:
                    x0, y0, x1, y1 = line["bbox"]
                    tokens.append(Token(" ".join(text.split()), x0, y0, x1, y1))
        text = page.get_text()
        v, h = _segments(page)
        usable = text_layer_usable(page, [t.text for t in tokens])
        merged = merge_stacked_times(tokens)
        if merged is not tokens:  # wrapped time ranges, for the detectors that read the text line by line
            old = {id(t) for t in tokens}
            text += "\n" + "\n".join(t.text for t in merged if id(t) not in old)
            tokens = merged
        p = Page(i + 1, text, tokens, page.rect.width, page.rect.height, "text", v, h)
        scanned = not usable and has_ink(page)
        if scanned and doc.ocr_available and ocr_done < MAX_OCR_PAGES:
            # Scanned page: render and read it like a photo.
            from PIL import Image

            pix = page.get_pixmap(dpi=200)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            ocr_page = _ocr_page(img, i + 1)
            ocr_page.v_lines, ocr_page.h_lines = max(v, ocr_page.v_lines), max(h, ocr_page.h_lines)
            p = ocr_page
            ocr_done += 1
            doc.ocr_used = True
        elif scanned and not doc.ocr_available:
            doc.warnings.append(f"page {i + 1} is a scan and text recognition is not available")
        doc.pages.append(p)
    if pdf.page_count > MAX_PDF_PAGES:
        doc.warnings.append(f"only the first {MAX_PDF_PAGES} of {pdf.page_count} pages were analysed")


def _cell_text(v: Any, number_format: Optional[str] = None) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.hour or v.minute:
            return v.strftime("%Y-%m-%d %H:%M") if v.year > 1900 else v.strftime("%H:%M")
        return v.strftime("%Y-%m-%d")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and number_format and "h" in number_format.lower() and 0 <= v < 1:
        minutes = round(v * 24 * 60)
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = " ".join(str(v).split())
    return s or None


def _add_sheet(doc: Document, name: str, rows: list[list[Optional[str]]], raw_numeric: int) -> None:
    tokens = [Token(t, c, r, c + 1, r + 1) for r, row in enumerate(rows) for c, t in enumerate(row) if t]
    width = max((len(r) for r in rows), default=0)
    text = "\n".join("\t".join(t or "" for t in row) for row in rows)
    filled = len(tokens)
    # a sheet is a grid by construction; count its rows/columns as grid lines when it is table-like
    grid = filled >= 6 and width >= 2
    doc.pages.append(Page(len(doc.pages) + 1, text, tokens, float(width), float(len(rows)), "cells",
                          width + 1 if grid else 0, len(rows) + 1 if grid else 0, name=name))
    doc.total_cells += filled
    doc.numeric_cells += raw_numeric


def _extract_xlsx(wb, doc: Document) -> None:
    for ws in wb.worksheets[:MAX_SHEETS]:
        rows: list[list[Optional[str]]] = []
        numeric = 0
        for row in ws.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLS):
            out = []
            for cell in row:
                v = getattr(cell, "value", None)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    numeric += 1
                out.append(_cell_text(v, getattr(cell, "number_format", None)))
            rows.append(out)
        while rows and not any(rows[-1]):
            rows.pop()
        _add_sheet(doc, ws.title, rows, numeric)
    doc.page_count = len(doc.pages)
    wb.close()


def _extract_xls(book, doc: Document) -> None:
    import xlrd

    for si in range(min(book.nsheets, MAX_SHEETS)):
        sh = book.sheet_by_index(si)
        rows: list[list[Optional[str]]] = []
        numeric = 0
        for r in range(min(sh.nrows, MAX_ROWS)):
            out = []
            for c in range(min(sh.ncols, MAX_COLS)):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    y, mo, d, hh, mi, ss = xlrd.xldate_as_tuple(cell.value, book.datemode)
                    out.append(f"{hh:02d}:{mi:02d}" if y == 0 else
                               (f"{y:04d}-{mo:02d}-{d:02d} {hh:02d}:{mi:02d}" if hh or mi else f"{y:04d}-{mo:02d}-{d:02d}"))
                else:
                    if cell.ctype == xlrd.XL_CELL_NUMBER:
                        numeric += 1
                    out.append(_cell_text(cell.value) if cell.ctype != xlrd.XL_CELL_EMPTY else None)
            rows.append(out)
        _add_sheet(doc, sh.name, rows, numeric)
        book.unload_sheet(si)
    doc.page_count = len(doc.pages)


def _extract_csv(text: str, doc: Document) -> None:
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows: list[list[Optional[str]]] = []
    numeric = 0
    for i, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if i >= MAX_ROWS:
            break
        out = []
        for v in row[:MAX_COLS]:
            v = " ".join(v.split())
            if v.replace(".", "", 1).replace("-", "", 1).replace(",", "").isdigit():
                numeric += 1
            out.append(v or None)
        rows.append(out)
    _add_sheet(doc, "csv", rows, numeric)
    doc.page_count = 1


# ------------------------------------------------------------------ images (OCR)

def _prepare(img):
    from PIL import ImageOps

    img = img.convert("L")
    longest = max(img.size)
    if longest < 1400:
        f = 1800 / longest
        img = img.resize((int(img.width * f), int(img.height * f)))
    elif longest > 3200:
        f = 3000 / longest
        img = img.resize((int(img.width * f), int(img.height * f)))
    return ImageOps.autocontrast(img)


def _ocr_tokens(img, psm: int = 11, words_only: bool = False) -> tuple[list[Token], int]:
    """OCR tokens grouped into text lines (or single words when `words_only`), with pixel boxes."""
    import pytesseract

    d = pytesseract.image_to_data(img, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
    lines: dict[tuple, list[int]] = {}
    for i, word in enumerate(d["text"]):
        try:
            conf = float(d["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if word.strip() and conf >= 40:
            key = (i,) if words_only else (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            lines.setdefault(key, []).append(i)
    tokens = []
    for idx in lines.values():
        words = " ".join(d["text"][i] for i in idx)
        x0 = min(d["left"][i] for i in idx)
        y0 = min(d["top"][i] for i in idx)
        x1 = max(d["left"][i] + d["width"][i] for i in idx)
        y1 = max(d["top"][i] + d["height"][i] for i in idx)
        tokens.append(Token(" ".join(words.split()), x0, y0, x1, y1))
    tokens.sort(key=lambda t: (round(t.cy / 12), t.x0))
    return tokens, sum(len(v) for v in lines.values())


def _grid_lines(img) -> tuple[int, int]:
    import cv2
    import numpy as np

    a = np.array(img)
    bw = cv2.adaptiveThreshold(a, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10)
    h, w = bw.shape
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(w // 25, 10), 1)))
    vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(h // 25, 10))))
    n_h = cv2.connectedComponents(horiz)[0] - 1
    n_v = cv2.connectedComponents(vert)[0] - 1
    return int(n_v), int(n_h)


def _readable_words(tokens: list[Token]) -> int:
    """Confident words that look like real words (3+ letters): garbage from sideways text scores low."""
    return sum(1 for t in tokens for w in t.text.split() if len(w) >= 3 and sum(c.isalpha() for c in w) >= 3)


def _ocr_page(img, number: int) -> Page:
    from PIL import Image

    g = _prepare(img)
    tokens, words = _ocr_tokens(g)
    # Photographed sideways or upside down? Keep the orientation that clearly reads best.
    best_angle, best_score = 0, _readable_words(tokens)
    for angle in (90, 270, 180):
        if angle == 180 and best_score >= 15:
            break  # upright or sideways already found; upside-down check only when nothing reads
        t2, _ = _ocr_tokens(g.rotate(angle, expand=True, resample=Image.BICUBIC))
        s2 = _readable_words(t2)
        if s2 >= 15 and s2 > best_score * 1.5:
            best_angle, best_score = angle, s2
    if best_angle:
        g = g.rotate(best_angle, expand=True, resample=Image.BICUBIC)
        tokens, words = _ocr_tokens(g)
    v, h = _grid_lines(g)
    tokens = merge_stacked_times(tokens)
    text = "\n".join(t.text for t in tokens)
    page = Page(number, text, tokens, float(g.width), float(g.height), "ocr", v, h)
    # Weekday labels of timetables are often printed vertically: read the page turned both ways too. Rotated
    # weekday labels are mapped back to page coordinates so the table detector sees them on their axis.
    if words >= 15:
        extra = []
        W, H = g.size
        for angle in (90, 270):
            t3, _ = _ocr_tokens(g.rotate(angle, expand=True, resample=Image.BICUBIC), words_only=True)
            extra.append(" ".join(t.text for t in t3))
            for t in t3:
                if weekday_of(t.text, True):
                    page.tokens.append(_unrotate(Token(t.text.strip("|.,:;"), t.x0, t.y0, t.x1, t.y1), angle, W, H))
        page.extra_text = "\n".join(extra)
    return page


def _unrotate(t: Token, angle: int, W: float, H: float) -> Token:
    """Maps a token found on the image rotated by `angle` (PIL, counter-clockwise, expand=True) back to the
    original image: 90° maps (x', y') -> (W - y', x'); 270° maps (x', y') -> (y', H - x')."""
    pts = [(t.x0, t.y0), (t.x1, t.y1)]
    if angle == 90:
        mapped = [(W - y, x) for x, y in pts]
    else:
        mapped = [(y, H - x) for x, y in pts]
    xs, ys = [p[0] for p in mapped], [p[1] for p in mapped]
    return Token(t.text, min(xs), min(ys), max(xs), max(ys))


def _extract_image(img, doc: Document) -> None:
    doc.page_count = 1
    if not doc.ocr_available:
        doc.warnings.append("text recognition (OCR) is not available on the server")
        g = _prepare(img)
        v, h = _grid_lines(g)
        doc.pages.append(Page(1, "", [], float(g.width), float(g.height), "ocr", v, h))
        return
    doc.ocr_used = True
    doc.pages.append(_ocr_page(img, 1))
