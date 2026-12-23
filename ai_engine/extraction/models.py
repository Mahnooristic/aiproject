"""Structured, validated output of timetable extraction (module 14, structured JSON generation).

Every lecture keeps its source page, the cells it came from and a confidence; missing values stay None
(never invented). The same models serve PDF, scanned PDF, image, Excel and CSV input.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from ..models import ClassType, DocumentMeta, EngineModel, MergeEvidence, TimeSlot

# 1.1: unbracketed department codes after teacher names
# 1.2: more time formats, afternoon slots without PM, days-across-the-top PDFs, scans with a footer
# 1.3: class names of other universities
ENGINE_VERSION = "extractor-1.3"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class Faculty(EngineModel):
    name: str  # display form, e.g. "Dr. Rab Nawaz"
    department: Optional[str] = None  # code printed after the name, e.g. "CS", "HUM"
    raw: str  # exactly as printed (lines joined)


class Lecture(EngineModel):
    id: str  # deterministic: same document -> same ids
    section_id: str
    day: str
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str = Field(pattern=r"^\d{2}:\d{2}$")
    slot_indices: list[int]  # teaching slot numbers as printed in the header (1..n)
    subject: str  # annotations such as "(2Hrs)" removed
    subject_raw: str  # exactly as printed (lines joined with spaces)
    annotations: list[str] = []  # e.g. ["2Hrs"], ["2Cr"]
    faculty: Optional[Faculty] = None
    room: Optional[str] = None
    class_type: ClassType
    merge_evidence: MergeEvidence = MergeEvidence.NONE
    source_page: int = Field(ge=1)
    source_cells: list[list[float]] = []  # [x0, y0, x1, y1] in page coordinates (points for PDFs, pixels for images)
    confidence: float = Field(ge=0, le=1)
    warnings: list[str] = []


class FreePeriod(EngineModel):
    day: str
    slot_index: int
    start: str
    end: str


class SectionTimetable(EngineModel):
    section_id: str  # e.g. "BCS-FA26-1A", "BAG-FA23-7 Agro"
    heading_raw: str
    program: Optional[str] = None  # BCS
    batch: Optional[str] = None  # FA26
    semester_number: Optional[int] = None  # 1
    section_letter: Optional[str] = None  # A
    group_label: Optional[str] = None  # "Agro", "Soil S"
    enrollment: Optional[int] = None  # the number printed in brackets, e.g. "(25)"
    home_rooms: list[str] = []  # rooms listed above the grid
    source_page: int = Field(ge=1)
    days: list[str] = []
    lectures: list[Lecture] = []
    free_periods: list[FreePeriod] = []
    confidence: float = Field(ge=0, le=1)
    warnings: list[str] = []


class ValidationIssue(EngineModel):
    level: Literal["error", "warning"]
    code: str
    message: str
    section_id: Optional[str] = None
    page: Optional[int] = None


class TimetableValidation(EngineModel):
    passed: bool
    errors: int = 0
    warnings: int = 0
    issues: list[ValidationIssue] = []


class ExtractionStats(EngineModel):
    pages: int = 0
    pages_text: int = 0  # read from the digital text layer
    pages_ocr: int = 0  # read with OCR (scans, photos)
    sections: int = 0
    lectures: int = 0
    labs: int = 0
    labs_consolidated: int = 0  # two-slot labs recorded once
    extended: int = 0
    free_periods: int = 0
    faculty: int = 0
    rooms: int = 0
    duration_ms: int = 0


class FacultySummary(EngineModel):
    name: str
    department: Optional[str] = None
    lectures: int
    sections: list[str]


class ExtractionResult(EngineModel):
    engine_version: str = ENGINE_VERSION
    source_sha256: Optional[str] = None
    file_type: str
    document: DocumentMeta
    slots: list[TimeSlot] = []
    days: list[str] = []
    sections: list[SectionTimetable] = []
    faculty: list[FacultySummary] = []
    rooms: list[str] = []
    stats: ExtractionStats = ExtractionStats()
    validation: TimetableValidation = TimetableValidation(passed=True)
    methods: list[str] = []  # tools actually used, e.g. ["pymupdf-text", "vector-grid"]
    warnings: list[str] = []
