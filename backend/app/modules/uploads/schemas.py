from __future__ import annotations

from datetime import datetime
from typing import Optional

from ...schemas.common import ApiSchema
from .models import FileKind, UploadDoc, UploadStatus


# Exact wording required by the master prompt for a rejected file (the app shows the same text).
INVALID_TITLE = "Invalid Timetable File"
INVALID_MESSAGE = ("This file cannot be used to generate your timetable. "
                   "Please share your official university timetable.")


class ValidationStepOut(ApiSchema):
    key: str
    name: str
    status: str  # passed | warning | failed | skipped
    detail: str = ""


class ValidationOut(ApiSchema):
    decision: str  # valid | uncertain | invalid
    confidence: float
    activatable: bool  # only a valid timetable may ever become an active timetable
    title: str  # headline for the result screen
    message: str
    reason: Optional[str] = None  # the specific reason, when available
    evidence: list[str] = []
    document_type: str
    steps: list[ValidationStepOut] = []
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    version_source: Optional[str] = None
    document_date: Optional[str] = None
    institution: Optional[str] = None
    campus: Optional[str] = None
    document_title: Optional[str] = None
    section_count: int = 0
    sections: list[str] = []  # first 50
    programs: list[str] = []
    batches: list[str] = []
    page_count: int = 0
    ocr_used: bool = False
    duration_ms: int = 0
    engine_version: str = ""

    @classmethod
    def of(cls, v: dict) -> "ValidationOut":
        decision = v["decision"]
        title, message = {
            "valid": ("Timetable verified", "This is a university timetable. You can continue to choose your classes."),
            "uncertain": ("Could not confirm this timetable",
                          "We could not confirm that this is your official university timetable, so it has not "
                          "been used. Share the official timetable file, or try again."),
            "invalid": (INVALID_TITLE, INVALID_MESSAGE),
        }[decision]
        return cls(decision=decision, confidence=v["confidence"], activatable=decision == "valid", title=title,
                   message=message, reason=v.get("reason"), evidence=v.get("evidence", []),
                   document_type=v.get("document_type", "unknown"),
                   steps=[ValidationStepOut(key=s["key"], name=s["name"], status=s["status"], detail=s.get("detail", ""))
                          for s in v.get("steps", [])],
                   semester=v.get("semester"), version_label=v.get("version_label"),
                   version_number=v.get("version_number"), version_source=v.get("version_source"),
                   document_date=v.get("document_date"), institution=v.get("institution"), campus=v.get("campus"),
                   document_title=v.get("title"), section_count=v.get("section_count", 0),
                   sections=v.get("sections", [])[:50], programs=v.get("programs", []), batches=v.get("batches", []),
                   page_count=v.get("page_count", 0), ocr_used=v.get("ocr_used", False),
                   duration_ms=v.get("duration_ms", 0), engine_version=v.get("engine_version", ""))


class ValidationProgressOut(ApiSchema):
    step: int  # completed steps, 0..total
    total: int
    key: Optional[str] = None
    name: Optional[str] = None


class ExtractionProgressOut(ApiSchema):
    step: int  # completed modules, 0..total (14)
    total: int
    key: Optional[str] = None
    name: Optional[str] = None


class ExtractionOut(ApiSchema):
    """Summary of the timetable read from the file (Phase 05). The full result: GET /uploads/{id}/preview."""
    engine_version: str
    sections: int
    lectures: int
    labs: int
    labs_consolidated: int = 0  # labs over two slots, each recorded once
    extended: int = 0
    faculty: int = 0
    rooms: int = 0
    pages: int = 0
    pages_ocr: int = 0
    duration_ms: int = 0
    validation_passed: bool
    validation_errors: int = 0
    validation_warnings: int = 0
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    institution: Optional[str] = None
    campus: Optional[str] = None
    document_date: Optional[str] = None
    content_fingerprint: Optional[str] = None
    confidence: float = 0
    reused: bool = False  # the same file had been extracted before: the stored result was used
    warnings: list[str] = []

    @classmethod
    def of(cls, e: dict) -> "ExtractionOut":
        return cls.model_validate({k: v for k, v in e.items() if k in cls.model_fields})


class UploadOut(ApiSchema):
    id: str
    original_filename: str
    file_type: FileKind
    mime_type: str
    size_bytes: int
    sha256: str
    status: UploadStatus
    source: str
    source_app: Optional[str] = None
    content_stored: bool
    duplicate: bool = False  # True when this exact file was already uploaded by the same user
    created_at: datetime
    status_updated_at: datetime
    cancelled_at: Optional[datetime] = None
    activatable: bool = False  # true only for status "validated" with decision "valid"
    validation: Optional[ValidationOut] = None  # present once validation finished
    validation_progress: Optional[ValidationProgressOut] = None  # while validating
    validation_error: Optional[str] = None  # status "failed": why the check could not run (retry is possible)
    validation_attempts: int = 0
    failed_stage: Optional[str] = None  # status "failed": "validation" or "extraction"
    extraction: Optional[ExtractionOut] = None  # status "extracted"
    extraction_progress: Optional[ExtractionProgressOut] = None  # status "processing"
    extraction_error: Optional[str] = None  # status "failed" in the extraction stage

    @classmethod
    def of(cls, u: UploadDoc, *, duplicate: bool = False) -> "UploadOut":
        from .processing import is_activatable

        v = ValidationOut.of(u.validation) if u.validation and u.validation.get("decision") else None
        p = u.validation_progress
        ep = u.extraction_progress
        return cls(id=u.id, original_filename=u.original_filename, file_type=u.file_type, mime_type=u.mime_type,
                   size_bytes=u.size_bytes, sha256=u.sha256, status=u.status, source=u.source,
                   source_app=u.source_app, content_stored=u.gridfs_id is not None, duplicate=duplicate,
                   created_at=u.created_at, status_updated_at=u.status_updated_at, cancelled_at=u.cancelled_at,
                   activatable=is_activatable(u),
                   validation=v if u.status != "cancelled" else None,
                   validation_progress=ValidationProgressOut(step=p.get("step", 0), total=p.get("total", 10),
                                                             key=p.get("key"), name=p.get("name"))
                   if p and u.status == "validating" else None,
                   validation_error=u.validation_error if u.status == "failed" else None,
                   validation_attempts=u.validation_attempts,
                   failed_stage=u.failed_stage if u.status == "failed" else None,
                   extraction=ExtractionOut.of(u.extraction) if u.extraction and u.status == "extracted" else None,
                   extraction_progress=ExtractionProgressOut(step=ep.get("step", 0), total=ep.get("total", 14),
                                                             key=ep.get("key"), name=ep.get("name"))
                   if ep and u.status == "processing" else None,
                   extraction_error=u.extraction_error if u.status == "failed" else None)


class UploadListOut(ApiSchema):
    items: list[UploadOut]
    limits: "UploadLimitsOut"


class UploadLimitsOut(ApiSchema):
    max_bytes: int
    extensions: list[str]


UploadListOut.model_rebuild()


# ---------------------------------------------------------------- Phase 05: extraction preview

class FacultyOut(ApiSchema):
    name: str
    department: Optional[str] = None
    raw: str


class LectureOut(ApiSchema):
    id: str
    day: str
    start: str  # HH:MM, 24-hour
    end: str
    slot_indices: list[int]
    subject: str
    subject_raw: str  # as printed
    annotations: list[str] = []  # e.g. "2Hrs", "2Cr"
    faculty: Optional[FacultyOut] = None  # None when the timetable prints no teacher (never invented)
    room: Optional[str] = None  # None when no room is printed
    class_type: str  # lecture | laboratory | extended
    merge_evidence: str  # none | merged_cell | identical_adjacent_cells
    source_page: int
    source_cells: list[list[float]] = []  # cell boxes on the page (PDF points / image pixels) for provenance
    confidence: float
    warnings: list[str] = []


class SectionBriefOut(ApiSchema):
    section_id: str
    heading: str
    program: Optional[str] = None
    batch: Optional[str] = None
    semester_number: Optional[int] = None
    section_letter: Optional[str] = None
    group_label: Optional[str] = None
    source_page: int
    lectures: int
    confidence: float


class SectionOut(SectionBriefOut):
    enrollment: Optional[int] = None
    home_rooms: list[str] = []
    days: list[str]
    free_periods: int
    warnings: list[str] = []
    items: list[LectureOut]


class SlotOut(ApiSchema):
    index: int
    label: str
    start: str
    end: str
    is_break: bool = False


class PreviewOut(ApiSchema):
    upload_id: str
    extraction: ExtractionOut
    slots: list[SlotOut]
    sections: list[SectionBriefOut]  # every section in the document
    section: Optional[SectionOut] = None  # the one asked for with ?section= (or the only one)

    @classmethod
    def of(cls, upload: UploadDoc, result, section_id: Optional[str]) -> "PreviewOut":
        def brief(s) -> dict:
            return dict(section_id=s.section_id, heading=s.heading_raw, program=s.program, batch=s.batch,
                        semester_number=s.semester_number, section_letter=s.section_letter,
                        group_label=s.group_label, source_page=s.source_page, lectures=len(s.lectures),
                        confidence=s.confidence)

        chosen = None
        if section_id is not None:
            chosen = next((s for s in result.sections if s.section_id == section_id), None)
        elif len(result.sections) == 1:
            chosen = result.sections[0]
        section = None
        if chosen is not None:
            section = SectionOut(**brief(chosen), enrollment=chosen.enrollment, home_rooms=chosen.home_rooms,
                                 days=chosen.days, free_periods=len(chosen.free_periods), warnings=chosen.warnings,
                                 items=[LectureOut.model_validate(x.model_dump(mode="json", exclude={"section_id"}))
                                        for x in chosen.lectures])
        return cls(upload_id=upload.id, extraction=ExtractionOut.of(upload.extraction or {}),
                   slots=[SlotOut.model_validate(x.model_dump(mode="json")) for x in result.slots],
                   sections=[SectionBriefOut(**brief(s)) for s in result.sections], section=section)
