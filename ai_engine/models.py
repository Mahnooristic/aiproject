"""Pydantic base models shared by the AI engine.

Phase 01 defines the vocabulary; the extraction pipeline that fills these models
is implemented in later phases. Every extracted session must keep its source
page and confidence so nothing reaches a user without being traceable.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class EngineModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClassType(str, Enum):
    LECTURE = "lecture"
    LAB = "laboratory"
    EXTENDED = "extended"


class MergeEvidence(str, Enum):
    NONE = "none"
    MERGED_CELL = "merged_cell"
    IDENTICAL_ADJACENT = "identical_adjacent_cells"


class Decision(str, Enum):
    ACCEPT = "accept"
    UNCERTAIN = "uncertain"
    REJECT = "reject"


class TimeSlot(EngineModel):
    index: int = Field(ge=0, description="1-based teaching slot number; 0 for a break column")
    label: str
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str = Field(pattern=r"^\d{2}:\d{2}$")
    is_break: bool = False


class DocumentMeta(EngineModel):
    institution: Optional[str] = None
    campus: Optional[str] = None
    title: Optional[str] = None
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None
    page_count: int = 0
    producer: Optional[str] = None


class ClassificationResult(EngineModel):
    decision: Decision
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = []


class ExtractedSession(EngineModel):
    section: str
    day: str
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str = Field(pattern=r"^\d{2}:\d{2}$")
    slot_indices: list[int] = []
    subject: str
    faculty: Optional[str] = None
    room: Optional[str] = None
    class_type: ClassType
    merge_evidence: MergeEvidence = MergeEvidence.NONE
    source_page: int = Field(ge=1)
    confidence: float = Field(ge=0, le=1)
    warnings: list[str] = []
