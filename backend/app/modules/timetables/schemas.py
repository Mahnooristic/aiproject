from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field, field_validator

from ...schemas.common import ApiSchema
from .models import UserTimetableDoc


class CandidateOut(ApiSchema):
    key: str
    label: str
    detail: str = ""
    score: Optional[float] = None
    department: Optional[str] = None
    spellings: list[str] = []
    lectures: int = 0
    sections: list[str] = []
    source_pages: list[int] = []


class MatchOut(ApiSchema):
    upload_id: str
    kind: str  # student | faculty
    status: str  # matched | needs_confirmation | not_found
    message: str
    query: str
    selected: Optional[str] = None
    method: Optional[str] = None
    multiple: bool = False  # faculty may choose several printed spellings of their own name
    candidates: list[CandidateOut] = []
    evidence: list[str] = []
    warnings: list[str] = []


class DraftIn(ApiSchema):
    upload_id: str = Field(min_length=32, max_length=32)
    keys: Optional[list[str]] = Field(default=None, max_length=5,
                                      description="The chosen candidate key(s) when the match needs confirmation")


class SessionEditIn(ApiSchema):
    subject: Optional[str] = Field(default=None, max_length=120)
    room: Optional[str] = Field(default=None, max_length=60, description='"" = not printed')
    faculty: Optional[str] = Field(default=None, max_length=120, description='"" = not printed')

    @field_validator("subject")
    @classmethod
    def _subject(cls, v):
        if v is not None and not v.strip():
            raise ValueError("subject cannot be empty")
        return v


class SessionOut(ApiSchema):
    id: str
    day: str
    start: str
    end: str
    slot_indices: list[int]
    subject: str
    annotations: list[str] = []
    room: Optional[str] = None
    faculty: Optional[str] = None
    faculty_department: Optional[str] = None
    class_type: str
    sections: list[str]
    consolidated: bool
    merge_evidence: str
    source_pages: list[int]
    confidence: float
    warnings: list[str] = []
    edited_fields: list[str] = []
    original: dict = {}


class DayOut(ApiSchema):
    day: str
    sessions: list[SessionOut]


class MatchInfoOut(ApiSchema):
    kind: str
    keys: list[str]
    labels: list[str]
    status: str
    method: Optional[str] = None
    chosen_by_user: bool
    query: str
    evidence: list[str] = []
    warnings: list[str] = []


class TimetableOut(ApiSchema):
    id: str
    status: str
    role: str
    upload_id: str
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None
    institution: Optional[str] = None
    match: MatchInfoOut
    session_count: int
    lab_count: int
    edited: bool
    created_at: datetime
    confirmed_at: Optional[datetime] = None
    filename: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    detection: Optional[str] = None
    archived_at: Optional[datetime] = None
    archived_reason: Optional[str] = None
    replaced_by: Optional[str] = None
    replaces: Optional[str] = None
    declined_at: Optional[datetime] = None
    week: list[DayOut]  # every timetable day (or only ?day=)
    version_check: Optional["VersionCheckOut"] = None  # with a new draft: how it relates to your active one

    @classmethod
    def of(cls, t: UserTimetableDoc, day: Optional[str] = None) -> "TimetableOut":
        days = [d for d in t.days if day is None or d == day]
        week = [DayOut(day=d, sessions=[SessionOut(**s.model_dump(), edited_fields=sorted(s.original))
                                        for s in t.sessions if s.day == d]) for d in days]
        return cls(id=t.id, status=t.status, role=t.role, upload_id=t.upload_id, semester=t.semester,
                   version_label=t.version_label, version_number=t.version_number, document_date=t.document_date,
                   institution=t.institution, match=MatchInfoOut(**t.match.model_dump()),
                   session_count=len(t.sessions), lab_count=sum(s.class_type == "laboratory" for s in t.sessions),
                   edited=t.edited, created_at=t.created_at, confirmed_at=t.confirmed_at, filename=t.filename,
                   uploaded_at=t.uploaded_at, detection=t.detection, archived_at=t.archived_at,
                   archived_reason=t.archived_reason, replaced_by=t.replaced_by, replaces=t.replaces,
                   declined_at=t.declined_at, week=week)


class TimetableBriefOut(ApiSchema):
    id: str
    status: str
    upload_id: str
    semester: Optional[str] = None
    version_label: Optional[str] = None
    labels: list[str]
    session_count: int
    created_at: datetime
    confirmed_at: Optional[datetime] = None


class TimetableListOut(ApiSchema):
    items: list[TimetableBriefOut]
    active_id: Optional[str] = None


class AliasOut(ApiSchema):
    id: str
    alias_key: str
    label: str
    created_at: datetime


# ---------------------------------------------------------------- Phase 07: versions

class VersionInfoOut(ApiSchema):
    label: str
    filename: str
    university: Optional[str] = None
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    sha256: str
    content_fingerprint: Optional[str] = None
    timetable_id: Optional[str] = None


class ClassBriefOut(ApiSchema):
    day: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    subject: Optional[str] = None
    room: Optional[str] = None
    faculty: Optional[str] = None
    class_type: Optional[str] = None


class ClassChangeOut(ApiSchema):
    subject: Optional[str] = None
    old: ClassBriefOut
    new: ClassBriefOut
    fields: dict  # field -> {"old": ..., "new": ...}


class DifferencesOut(ApiSchema):
    available: bool
    added: list[ClassBriefOut]
    removed: list[ClassBriefOut]
    changed: list[ClassChangeOut]
    moved: list[ClassChangeOut]  # same class at another day / time
    unchanged: int
    total_changes: int


class VersionCheckOut(ApiSchema):
    kind: str  # first | duplicate | same_content | new_version | older_version | different_semester | unknown_version | invalid
    title: str  # e.g. "New Timetable Version Detected"
    lines: list[str]
    same_file: bool = False
    filename_differs: bool = False
    replace_allowed: bool
    requires: dict[str, bool] = {}  # switch_semester / accept_older / accept_unknown must be sent with Replace
    actions: list[str]  # replace / keep / cancel
    current: Optional[VersionInfoOut] = None
    incoming: VersionInfoOut
    differences: Optional[DifferencesOut] = None


class ConfirmIn(ApiSchema):
    """"Replace Timetable". The flags confirm what the version check asked for."""
    switch_semester: bool = False
    accept_older: bool = False
    accept_unknown: bool = False


class VersionRecordOut(ApiSchema):
    id: str
    upload_id: str
    filename: str
    university: Optional[str] = None
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    sha256: str
    content_fingerprint: Optional[str] = None
    validation_status: str
    extraction_id: Optional[str] = None
    detected: Optional[str] = None
    decision: str
    timetable_ids: list[str] = []


class HistoryItemOut(TimetableBriefOut):
    version_label: Optional[str] = None
    filename: Optional[str] = None
    archived_at: Optional[datetime] = None
    archived_reason: Optional[str] = None
    replaced_by: Optional[str] = None
    declined_at: Optional[datetime] = None


class ReminderOut(ApiSchema):
    id: str
    timetable_id: str
    session_id: str
    class_day: str
    class_start: str
    day: str
    remind_at: str
    lead_minutes: int
    timezone: str
    subject: str
    room: Optional[str] = None
    class_type: str
    status: str
    next_fire_at: datetime


class LectureRecordOut(ApiSchema):
    session_id: str
    day: str
    start: str
    end: str
    subject: str
    room: Optional[str] = None
    faculty: Optional[str] = None
    class_type: str
    consolidated: bool = False
    sections: list[str] = []


class NextClassOut(LectureRecordOut):
    starts_at: datetime  # UTC
    ends_at: datetime
    in_progress: bool


class NotificationOut(ApiSchema):
    id: str
    kind: str  # invalid_file | new_version | activated | kept_current | archived | reminder
    title: str
    body: str
    at: datetime  # UTC
    upcoming: bool = False  # a reminder that has not fired yet
    route: Optional[str] = None  # where the app opens it


class DashboardOut(ApiSchema):
    has_timetable: bool
    active_timetable_id: Optional[str] = None
    semester: Optional[str] = None
    version_label: Optional[str] = None
    university: Optional[str] = None
    labels: list[str] = []
    session_count: int = 0
    lab_count: int = 0
    reminders_scheduled: int = 0
    revision: int = 0
    activated_at: Optional[datetime] = None
    today: str
    today_classes: list[LectureRecordOut] = []
    next_reminder: Optional[ReminderOut] = None
    next_class: Optional[NextClassOut] = None  # in progress, or the next one (with real dates for a countdown)
    server_time: Optional[datetime] = None  # UTC, so the app's countdown does not depend on the phone clock
    timezone: Optional[str] = None
    pending_review_id: Optional[str] = None  # a draft waiting for Replace / Keep Current / Cancel


TimetableOut.model_rebuild()
