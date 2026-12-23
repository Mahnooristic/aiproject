"""Result of classifying one document. Stored with the upload (MongoDB `uploads.validation`) and shown in the app."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from ..models import EngineModel

ENGINE_VERSION = "classifier-1.1"

StepKey = Literal["mime", "integrity", "text", "tables", "classification", "indicators", "semester_version",
                  "batch_section", "confidence", "decision"]
StepStatus = Literal["passed", "warning", "failed", "skipped"]
Decision = Literal["valid", "uncertain", "invalid"]

# The ten pipeline steps, in order (the app shows them on the validation progress screen).
STEPS: list[tuple[StepKey, str]] = [
    ("mime", "File type check"),
    ("integrity", "File integrity"),
    ("text", "Text extraction"),
    ("tables", "Table detection"),
    ("classification", "Document classification"),
    ("indicators", "Timetable indicators"),
    ("semester_version", "Semester and version"),
    ("batch_section", "Batches and sections"),
    ("confidence", "Confidence"),
    ("decision", "Final decision"),
]


class StepResult(EngineModel):
    key: StepKey
    name: str
    status: StepStatus
    detail: str = ""
    duration_ms: int = 0


class IndicatorCounts(EngineModel):
    weekdays: int = 0
    time_slots: int = 0
    subjects: int = 0
    course_codes: int = 0
    rooms: int = 0
    faculty: int = 0
    university_terms: int = 0
    timetable_terms: int = 0
    sections: int = 0


class TableSummary(EngineModel):
    kind: Literal["day_time_matrix", "grid", "none"] = "none"
    matrix_pages: int = 0  # pages (or sheets) where weekdays and time slots form the two axes of a table
    grid_pages: int = 0  # pages with a drawn or cell grid
    days_on_axis: list[str] = []
    slots_on_axis: int = 0


class ValidationReport(EngineModel):
    engine_version: str = ENGINE_VERSION
    decision: Decision
    confidence: float = Field(ge=0, le=1)
    document_type: str  # timetable | assignment | book | invoice | fee_challan | result_card | exam_datesheet | ...
    reason: Optional[str] = None  # one user-facing sentence
    evidence: list[str] = []  # what was found / missing (shown under "Details")
    steps: list[StepResult] = []
    file_type: Optional[str] = None
    page_count: int = 0
    text_chars: int = 0
    ocr_used: bool = False
    indicators: IndicatorCounts = IndicatorCounts()
    table: TableSummary = TableSummary()
    institution: Optional[str] = None
    campus: Optional[str] = None
    title: Optional[str] = None
    semester: Optional[str] = None  # "Fall 2026"
    version_label: Optional[str] = None  # "V-4"
    version_number: Optional[int] = None
    version_source: Optional[Literal["content", "filename"]] = None
    document_date: Optional[str] = None  # ISO date found in the document
    sections: list[str] = []  # e.g. BCS-FA26-1A (capped)
    section_count: int = 0
    programs: list[str] = []
    batches: list[str] = []
    duration_ms: int = 0

    @property
    def activatable(self) -> bool:
        """Only a confidently valid timetable may ever become a user's active timetable."""
        return self.decision == "valid"
