"""The 14-module timetable extraction pipeline.

    result = ExtractionPipeline(data, "timetable.pdf").run()          # -> ExtractionResult (validated JSON)

Module 1 (document classification) is the Phase 04 classifier: extraction runs ONLY for a document classified as
a valid timetable. Digital PDF pages are read from their text layer (no OCR); OCR is used only for scanned pages
and images. `steps()` yields after each module so a background job can report progress.
"""
from __future__ import annotations

import hashlib
import re
import time
from collections import defaultdict
from typing import Callable, Iterator, Optional

from pydantic import BaseModel

from ..classification import ValidationReport, classify_file
from ..classification.filecheck import check_file
from ..models import ClassType, DocumentMeta, MergeEvidence, TimeSlot
from . import layout as lay
from . import sources as src
from .models import (DAYS, ExtractionResult, ExtractionStats, FacultySummary, SectionTimetable)
from .normalize import class_label, clean_text, find_section, hhmm, parse_section
from .spreadsheet import sheet_grids
from .understanding import (assign, better, cell_lecture, consolidate, fields_from_lines, free_periods, incomplete,
                            ocr_fix_fields)
from .validate import validate

MODULES: list[tuple[str, str]] = [
    ("classification", "Document classification"), ("pdf", "PDF extraction"), ("excel", "Excel extraction"),
    ("csv", "CSV extraction"), ("preprocess", "Image preprocessing"), ("ocr", "OCR"), ("layout", "Layout detection"),
    ("table", "Table structure recognition"), ("understanding", "Timetable understanding"),
    ("faculty", "Faculty extraction"), ("sections", "Student section extraction"), ("normalize", "Data normalisation"),
    ("validation", "Timetable validation"), ("json", "Structured JSON generation"),
]


class ExtractionStep(BaseModel):
    key: str
    name: str
    status: str  # passed | warning | skipped | failed
    detail: str = ""
    duration_ms: int = 0


class ExtractionRefused(Exception):
    """The document is not a valid timetable: nothing is extracted (Phase 04 decision)."""

    def __init__(self, report: ValidationReport):
        super().__init__(report.reason or "not a valid timetable")
        self.report = report


class ExtractionFailed(Exception):
    pass


class ExtractionPipeline:
    def __init__(self, data: bytes, filename: str = "", declared_mime: Optional[str] = None, *,
                 classification: Optional[ValidationReport] = None, ocr_engine: str = "tesseract",
                 use_ocr: bool = True, max_pages: int = 300):
        self.data, self.filename, self.declared_mime = data, filename, declared_mime
        self.classification, self.ocr_engine, self.use_ocr, self.max_pages = classification, ocr_engine, use_ocr, max_pages
        self.results: list[ExtractionStep] = []
        self.result: Optional[ExtractionResult] = None
        self._pages: list[src.PageInput] = []
        self._grids: list[tuple[int, lay.PageGrid, list[str], Optional[src.PageInput]]] = []  # page, grid, headings, input
        self._sections: list[SectionTimetable] = []
        self._kind = ""
        self._methods: list[str] = []
        self._warnings: list[str] = []
        self._joins = 0
        self._ocr_pages: list[int] = []

    # ---------------------------------------------------------------- modules
    def _classification(self):
        if self.classification is None:
            self.classification = classify_file(self.data, self.filename, self.declared_mime, use_ocr=self.use_ocr)
        r = self.classification
        if r.decision != "valid":
            raise ExtractionRefused(r)
        import io

        self._kind = check_file(io.BytesIO(self.data), len(self.data), filename=self.filename or "file",
                                declared_mime=self.declared_mime).kind
        return "passed", f"valid timetable ({round(r.confidence * 100)} %), {self._kind.upper()}"

    def _pdf(self):
        if self._kind != "pdf":
            return "skipped", ""
        import pymupdf

        doc = pymupdf.open(stream=self.data, filetype="pdf")
        self._doc = doc
        n = min(doc.page_count, self.max_pages)
        scanned = []
        for i in range(n):
            p = src.pdf_page(doc, self.data, i)
            if p is None:
                scanned.append(i)
            else:
                self._pages.append(p)
                self._warnings += [f"page {i + 1}: {w}" for w in p.warnings]
        self._scanned = scanned
        if doc.page_count > n:
            self._warnings.append(f"only the first {n} of {doc.page_count} pages were processed")
        self._methods.append("pymupdf-text")
        if any("pdfplumber" in w for w in self._warnings):
            self._methods.append("pdfplumber-lines")
        return "passed", (f"{len(self._pages)} pages read from the text layer"
                          + (f"; {len(scanned)} scanned pages sent to OCR" if scanned else ""))

    def _excel(self):
        if self._kind not in ("xlsx", "xls"):
            return "skipped", ""
        return self._sheets("openpyxl" if self._kind == "xlsx" else "xlrd")

    def _csv(self):
        if self._kind != "csv":
            return "skipped", ""
        return self._sheets("pandas")

    def _sheets(self, tool: str):
        grids = sheet_grids(self._kind, self.data)
        self._methods.append(tool)
        for page, sheet, grid, heading in grids:
            self._grids.append((page, grid, heading, None))
        if not grids:
            raise ExtractionFailed("No sheet with weekdays and class times was found.")
        return "passed", f"{len(grids)} sheet(s) with a timetable grid"

    def _preprocess(self):
        images = []
        if self._kind in ("jpeg", "png"):
            from PIL import Image
            import io

            images = [(1, Image.open(io.BytesIO(self.data)))]
        elif self._kind == "pdf" and getattr(self, "_scanned", None):
            images = [(i + 1, src.render_pdf_page(self._doc, i)) for i in self._scanned]
        self._images = images
        if not images:
            return "skipped", ""
        self._methods.append("opencv-preprocess")
        return "passed", f"{len(images)} image(s): grayscale, scaling, deskew, contrast"

    def _ocr(self):
        if not getattr(self, "_images", None):
            return "skipped", ""
        if not self.use_ocr:
            raise ExtractionFailed("Text recognition (OCR) is not available on the server.")
        for number, img in self._images:
            p = src.ocr_page(img, number, engine=self.ocr_engine)
            self._pages.append(p)
            self._ocr_pages.append(number)
            self._warnings += [f"page {number}: {w}" for w in p.warnings]
        self._pages.sort(key=lambda p: p.number)
        self._methods.append("tesseract-ocr" if self.ocr_engine != "paddle" else "paddleocr")
        conf = [ln.conf for p in self._pages if p.source == "ocr" for ln in p.lines]
        return "passed", f"{len(self._ocr_pages)} page(s), mean word confidence {sum(conf) / max(len(conf), 1):.0%}"

    def _layout(self):
        if self._kind in ("xlsx", "xls", "csv"):
            return "passed", "spreadsheet cells give the layout directly"
        found = 0
        for p in self._pages:
            grid = lay.detect(p)
            if grid is None:
                self._warnings.append(f"page {p.number}: no timetable grid found")
                continue
            found += 1
            self._grids.append((p.number, grid, self._headings(p, grid), p))
        if not found:
            raise ExtractionFailed("No timetable grid (weekdays × time slots) could be found.")
        methods = sorted({g.method for _, g, _, _ in self._grids})
        self._methods += [m for m in methods if m not in self._methods]
        return ("passed" if found == len(self._pages) else "warning"), \
            f"timetable grid on {found} of {len(self._pages)} pages ({', '.join(methods)})"

    @staticmethod
    def _headings(p: src.PageInput, grid: lay.PageGrid) -> list[str]:
        """The section heading above the table: a line that reads as a section id, else the largest line."""
        above = [ln for ln in p.lines if not ln.rotated and ln.y1 <= grid.table_top + 2]
        parsed = [ln for ln in above if parse_section(ln.text)] if p.source != "ocr" else []
        if parsed:
            return [max(parsed, key=lambda ln: ln.size).text]
        if p.source == "ocr":
            found = [s for ln in above if (s := find_section(ln.text))]
            if found:
                return [_glued_group(found[0])]
        if p.source == "ocr" and p.image is not None and grid.table_top > 20:
            # very large heading text is often skipped by OCR on the full page: re-read the band above the table
            for scale in (0.5, 0.35, 1.0):
                for text in src.ocr_region_lines(p.image, (0, 0, p.width, grid.table_top), scale):
                    if found := find_section(text):
                        return [_glued_group(found)]
        if label := class_label([ln.text for ln in sorted(above, key=lambda ln: -ln.y0)]):
            return [label]
        return [max(above, key=lambda ln: (ln.size, -ln.y0)).text] if above else []

    def _table(self):
        cells = sum(len(g.cells) for _, g, _, _ in self._grids)
        merged = sum(1 for _, g, _, _ in self._grids for c in g.cells if c.merged and c.lines)
        filled = sum(1 for _, g, _, _ in self._grids for c in g.cells if c.lines)
        slots = self._grids[0][1].slot_columns
        self._slots = [TimeSlot(index=c.slot_index, label=c.label, start=hhmm(c.start), end=hhmm(c.end)) for c in slots]
        brk = [c for c in self._grids[0][1].columns if c.is_break and c.start is not None]
        self._slots += [TimeSlot(index=0, label=c.label, start=hhmm(c.start), end=hhmm(c.end), is_break=True) for c in brk]
        self._slots.sort(key=lambda s: s.start)
        return "passed", (f"{cells} cells ({filled} with a class, {merged} merged across slots); "
                          f"{len(slots)} slots" + (", 1 break" if brk else ""))

    def _understanding(self):
        for page, grid, headings, p in self._grids:
            info = parse_section(headings[0]) if headings else None
            sid = info["section_id"] if info else (class_label(headings) or (
                f"Sheet {page}" if grid.method == "cells" else f"Page {page}"))
            if not info and any(s.section_id == sid for s in self._sections):  # the name must identify one class
                sid = f"{sid} (page {page})"
            digital = p is not None and p.source == "pdf-text"
            conf_base = 1.0 if (p is None or digital) else None
            lectures = []
            for cell in grid.cells:
                if not cell.lines:
                    continue
                f = assign([ln.text for ln in sorted(cell.lines, key=lambda t: t.y0)]) if grid.method == "cells" \
                    else fields_from_lines(cell.lines, digital)
                if p is not None and not digital:
                    if incomplete(f) and p.image is not None:  # second, block-mode read of just this cell
                        again = src.ocr_region_lines(p.image, (cell.x0 + 2, cell.y0 + 2, cell.x1 - 2, cell.y1 - 2))
                        f = better(f, assign(again))
                    f = ocr_fix_fields(f)
                base = conf_base if conf_base is not None else round(sum(ln.conf for ln in cell.lines) / len(cell.lines), 3)
                lec = cell_lecture(cell, f, sid, page, base)
                if lec:
                    lectures.append(lec)
            lectures, joins = consolidate(lectures, fuzzy=p is not None and not digital)
            self._joins += joins
            sec_warn = list(grid.warnings)
            if not info:
                sec_warn.append("no section heading recognised" + (f" ({headings[0]!r})" if headings else ""))
            home = self._home_rooms(p, grid, headings) if p is not None else []
            conf = min([lec.confidence for lec in lectures], default=0.5)
            self._sections.append(SectionTimetable(
                section_id=sid, heading_raw=headings[0] if headings else "", source_page=page,
                days=[r.day for r in grid.rows], lectures=lectures, free_periods=free_periods(grid, lectures),
                home_rooms=home, confidence=conf, warnings=sec_warn,
                **({k: v for k, v in info.items() if k != "section_id"} if info else {})))
        n = sum(len(s.lectures) for s in self._sections)
        return "passed", f"{n} lectures in {len(self._sections)} sections; {self._joins} split labs consolidated"

    @staticmethod
    def _home_rooms(p: src.PageInput, grid: lay.PageGrid, headings: list[str]) -> list[str]:
        cand = [ln for ln in p.lines if not ln.rotated and ln.y1 <= grid.table_top + 2 and ln.cx > p.width * 0.6
                and (not headings or ln.text != headings[0]) and "timetable" not in ln.text.lower()]
        if not cand:
            return []
        best = max(cand, key=lambda ln: ln.y1)
        return [clean_text(x) for x in best.text.split(",") if x.strip()]

    def _faculty(self):
        agg: dict[tuple, dict] = defaultdict(lambda: {"lectures": 0, "sections": set(), "department": None})
        for s in self._sections:
            for lec in s.lectures:
                if lec.faculty:
                    a = agg[(lec.faculty.name.lower().replace(" ", ""), lec.faculty.department)]
                    a["name"], a["department"] = lec.faculty.name, lec.faculty.department
                    a["lectures"] += 1
                    a["sections"].add(s.section_id)
        self._faculty_list = sorted((FacultySummary(name=v["name"], department=v["department"], lectures=v["lectures"],
                                                    sections=sorted(v["sections"])) for v in agg.values()),
                                    key=lambda f: f.name.lower())
        return "passed", f"{len(self._faculty_list)} teachers"

    def _sections_step(self):
        recognised = sum(1 for s in self._sections if s.program)
        return ("passed" if recognised == len(self._sections) else "warning"), \
            f"{recognised} of {len(self._sections)} section headings recognised"

    def _normalize(self):
        rooms = sorted({lec.room for s in self._sections for lec in s.lectures if lec.room})
        self._rooms = rooms
        return "passed", f"times in 24-hour HH:MM, {len(rooms)} distinct rooms, annotations separated from subjects"

    def _validation(self):
        r = self.classification
        lectures = [lec for s in self._sections for lec in s.lectures]
        self.result = ExtractionResult(
            source_sha256=hashlib.sha256(self.data).hexdigest(), file_type=self._kind,
            document=DocumentMeta(institution=r.institution, campus=r.campus, title=r.title, semester=r.semester,
                                  version_label=r.version_label, version_number=r.version_number,
                                  document_date=r.document_date, page_count=r.page_count),
            slots=self._slots, days=[d for d in DAYS if any(d in s.days for s in self._sections)],
            sections=self._sections, faculty=self._faculty_list, rooms=self._rooms,
            stats=ExtractionStats(
                pages=r.page_count, pages_text=sum(1 for p in self._pages if p.source == "pdf-text"),
                pages_ocr=len(self._ocr_pages), sections=len(self._sections), lectures=len(lectures),
                labs=sum(1 for x in lectures if x.class_type == ClassType.LAB),
                labs_consolidated=sum(1 for x in lectures if x.class_type == ClassType.LAB and len(x.slot_indices) > 1),
                extended=sum(1 for x in lectures if x.class_type == ClassType.EXTENDED),
                free_periods=sum(len(s.free_periods) for s in self._sections), faculty=len(self._faculty_list),
                rooms=len(self._rooms)),
            methods=self._methods, warnings=self._warnings[:200])
        self.result.validation = validate(self.result)
        v = self.result.validation
        return ("passed" if v.passed else "failed"), f"{v.errors} errors, {v.warnings} warnings"

    def _json(self):
        self.result = ExtractionResult.model_validate(self.result.model_dump())  # round trip through the schema
        merged = sum(1 for s in self.result.sections for x in s.lectures if x.merge_evidence != MergeEvidence.NONE)
        return "passed", f"{len(self.result.model_dump_json()):,} bytes; {merged} multi-slot records"

    # ---------------------------------------------------------------- driver
    def steps(self) -> Iterator[ExtractionStep]:
        fns: list[Callable] = [self._classification, self._pdf, self._excel, self._csv, self._preprocess, self._ocr,
                               self._layout, self._table, self._understanding, self._faculty, self._sections_step,
                               self._normalize, self._validation, self._json]
        started = time.perf_counter()
        for (key, name), fn in zip(MODULES, fns):
            t0 = time.perf_counter()
            status, detail = fn()
            step = ExtractionStep(key=key, name=name, status=status, detail=detail,
                                  duration_ms=int((time.perf_counter() - t0) * 1000))
            self.results.append(step)
            yield step
        self.result.stats.duration_ms = int((time.perf_counter() - started) * 1000)

    def run(self) -> ExtractionResult:
        for _ in self.steps():
            pass
        return self.result


def _glued_group(heading: str) -> str:
    """OCR drops the space in a two-word group label ("Soil S" read as "SoilS")."""
    return re.sub(r"(\s[A-Z][a-z]+)([A-Z])(?=\s*\(|\s*$)", r"\1 \2", heading)


def extract_file(data: bytes, filename: str = "", declared_mime: Optional[str] = None, **kw) -> ExtractionResult:
    return ExtractionPipeline(data, filename, declared_mime, **kw).run()
