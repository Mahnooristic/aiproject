"""The ten-step document classification and validation pipeline.

    report = ValidationPipeline(data, "timetable.pdf", "application/pdf").run()

`steps()` yields after every step so the backend can store progress for the app's validation screen.
The pipeline only reads the bytes it is given: it has no database access and cannot change anything.
"""
from __future__ import annotations

import io
import time
from typing import Callable, Iterator, Optional

from . import extract as ex
from . import indicators as ix
from .classifier import Classification, Scored, classify, decide, score
from .filecheck import FileCheck, FileRejected, check_file, sanitize_filename
from .report import STEPS, IndicatorCounts, StepResult, TableSummary, ValidationReport
from .structure import TableFindings, detect_tables

_REJECTED_TYPE = {"empty_file": "empty", "unsupported_file_type": "unsupported", "content_mismatch": "unsupported",
                  "corrupt_file": "corrupt", "encrypted_file": "encrypted"}


class ValidationPipeline:
    def __init__(self, data: bytes, filename: str = "", declared_mime: Optional[str] = None, *, use_ocr: bool = True):
        self.data, self.filename, self.declared_mime, self.use_ocr = data, sanitize_filename(filename), declared_mime, use_ocr
        self.results: list[StepResult] = []
        self.report: Optional[ValidationReport] = None
        self._fatal: Optional[FileRejected] = None
        self._check: Optional[FileCheck] = None
        self._opened = None
        self._doc: Optional[ex.Document] = None
        self._tables: Optional[TableFindings] = None
        self._cls: Optional[Classification] = None
        self._ind: Optional[ix.Indicators] = None
        self._scored: Optional[Scored] = None
        self._meta: dict = {}

    def _lines(self):
        """Text units for the indicator detectors: each spreadsheet cell on its own, text lines otherwise."""
        for p in self._doc.pages:
            if p.source == "cells":
                yield from (t.text for t in p.tokens)
            else:
                yield from p.text.splitlines()
            if p.extra_text:
                yield from p.extra_text.splitlines()

    # ---------------------------------------------------------------- steps
    def _mime(self) -> tuple[str, str]:
        f = io.BytesIO(self.data)
        self._check = check_file(f, len(self.data), filename=self.filename, declared_mime=self.declared_mime)
        return "passed", f"{self._check.kind.upper()} ({self._check.mime_type})"

    def _integrity(self) -> tuple[str, str]:
        self._opened = ex.open_document(self._check.kind, self.data)
        return "passed", "The file opens correctly"

    def _text(self) -> tuple[str, str]:
        self._doc = ex.extract(self._check.kind, self._opened, use_ocr=self.use_ocr)
        d = self._doc
        chars = len(d.text.strip())
        how = "text recognition (OCR)" if d.ocr_used else "the file's text"
        detail = f"{chars:,} characters from {d.page_count} {'page' if d.page_count == 1 else 'pages'} using {how}"
        if d.warnings:
            detail += "; " + "; ".join(d.warnings)
        return ("passed" if chars else "warning"), detail

    def _tables_step(self) -> tuple[str, str]:
        self._tables = detect_tables(self._doc)
        t = self._tables
        if t.matrix_pages:
            return "passed", (f"Weekdays × time-slot table on {t.matrix_pages} of {len(self._doc.pages)} "
                              f"{'page' if len(self._doc.pages) == 1 else 'pages'}")
        if t.grid_pages:
            return "warning", "A table grid was found, but without weekdays and class times as headings"
        return "warning", "No table was found"

    def _classification(self) -> tuple[str, str]:
        self._ind = ix.detect(self._lines())
        self._cls = classify(self._doc, self._ind, self._tables)
        c = self._cls
        if c.label and c.strength >= 0.5:
            return "warning", f"Reads like {c.label}" + (f" ({', '.join(c.terms[:4])})" if c.terms else "")
        return "passed", "No signs of another document type (assignment, invoice, fee challan, book …)"

    def _indicators(self) -> tuple[str, str]:
        i = self._ind
        detail = (f"{len(i.weekdays)} weekdays, {i.time_slots} time slots, {len(i.subjects) + len(i.course_codes)} "
                  f"subjects/course codes, {len(i.rooms)} rooms, {len(i.faculty)} teachers")
        return ("passed" if len(i.weekdays) >= 3 and i.time_slots >= 2 else "warning"), detail

    def _semester_version(self) -> tuple[str, str]:
        text = self._doc.text
        sem = ix.semester(text)
        ver = ix.version(text)
        src = "content" if ver is not None else None
        if ver is None and sem:  # never decide from the file name alone; it only fills a gap, and says so
            ver = ix.version_from_filename(self.filename)
            src = "filename" if ver is not None else None
        inst, campus = ix.institution(text)
        lines = [ln for p in self._doc.pages[:3] for ln in p.text.splitlines()]
        self._meta = {"semester": sem, "version_number": ver, "version_label": f"V-{ver}" if ver is not None else None,
                      "version_source": src, "document_date": ix.document_date(text), "institution": inst,
                      "campus": campus, "title": ix.title(lines) or self._doc.title}
        parts = [x for x in (sem, self._meta["version_label"] and
                             (self._meta["version_label"] + (" (from the file name)" if src == "filename" else "")),
                             self._meta["document_date"]) if x]
        return ("passed" if sem else "warning"), (", ".join(parts) if parts else "No semester or version found")

    def _batch_section(self) -> tuple[str, str]:
        i = self._ind
        if i.sections:
            return "passed", (f"{len(i.sections)} sections"
                              + (f", programs {', '.join(sorted(i.programs)[:6])}" if i.programs else "")
                              + (f", batches {', '.join(sorted(i.batches)[:8])}" if i.batches else ""))
        return "warning", "No batch or section identifiers found"

    def _confidence(self) -> tuple[str, str]:
        self._scored = score(self._ind, self._tables, self._cls)
        return "passed", f"{round(self._scored.confidence * 100)} %"

    def _decision(self) -> tuple[str, str]:
        decision, reason, evidence = decide(self._doc, self._ind, self._tables, self._cls, self._scored)
        self._final = (decision, reason, evidence)
        status = {"valid": "passed", "uncertain": "warning", "invalid": "failed"}[decision]
        return status, {"valid": "Valid university timetable", "uncertain": "Could not be confirmed",
                        "invalid": "Not a timetable"}[decision]

    # ---------------------------------------------------------------- driver
    def steps(self) -> Iterator[StepResult]:
        fns: list[Callable[[], tuple[str, str]]] = [
            self._mime, self._integrity, self._text, self._tables_step, self._classification, self._indicators,
            self._semester_version, self._batch_section, self._confidence, self._decision]
        started = time.perf_counter()
        for (key, name), fn in zip(STEPS, fns):
            t0 = time.perf_counter()
            if self._fatal is not None:
                r = StepResult(key=key, name=name, status="skipped", detail="")
            else:
                try:
                    status, detail = fn()
                except FileRejected as e:
                    self._fatal = e
                    status, detail = "failed", e.message
                r = StepResult(key=key, name=name, status=status, detail=detail,
                               duration_ms=int((time.perf_counter() - t0) * 1000))
            self.results.append(r)
            yield r
        self.report = self._build(int((time.perf_counter() - started) * 1000))

    def run(self) -> ValidationReport:
        for _ in self.steps():
            pass
        return self.report

    def _build(self, ms: int) -> ValidationReport:
        if self._fatal is not None:
            e = self._fatal
            return ValidationReport(decision="invalid", confidence=0.0, document_type=_REJECTED_TYPE.get(e.code, "unsupported"),
                                    reason=e.message, steps=self.results, duration_ms=ms,
                                    file_type=self._check.kind if self._check else None)
        d, i, t = self._doc, self._ind, self._tables
        decision, reason, evidence = self._final
        doc_type = "timetable" if decision == "valid" else (self._cls.document_type if self._cls.label else
                                                            "timetable_candidate" if decision == "uncertain" else "unknown")
        sections = sorted(i.sections)
        return ValidationReport(
            decision=decision, confidence=self._scored.confidence, document_type=doc_type, reason=reason,
            evidence=evidence, steps=self.results, file_type=d.kind, page_count=d.page_count,
            text_chars=len(d.text.strip()), ocr_used=d.ocr_used,
            indicators=IndicatorCounts(weekdays=len(i.weekdays), time_slots=i.time_slots, subjects=len(i.subjects),
                                       course_codes=len(i.course_codes), rooms=len(i.rooms), faculty=len(i.faculty),
                                       university_terms=len(i.university_terms), timetable_terms=len(i.timetable_terms),
                                       sections=len(i.sections)),
            table=TableSummary(kind=t.kind, matrix_pages=t.matrix_pages, grid_pages=t.grid_pages,
                               days_on_axis=t.days_on_axis, slots_on_axis=t.slots_on_axis),
            sections=sections[:300], section_count=len(sections), programs=sorted(i.programs)[:50],
            batches=sorted(i.batches)[:50], duration_ms=ms, **self._meta)


def classify_file(data: bytes, filename: str = "", declared_mime: Optional[str] = None, *,
                  use_ocr: bool = True) -> ValidationReport:
    return ValidationPipeline(data, filename, declared_mime, use_ocr=use_ocr).run()
