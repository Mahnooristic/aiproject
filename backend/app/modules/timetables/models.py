"""`user_timetables` and `faculty_aliases` (Phase 06): personal records, always owned by one user.

A personal timetable is a COPY of the matched sessions taken from the shared extraction. Editing, confirming or
cancelling it never touches the shared `extracted_timetables` document or another user's records.

    draft --Replace / confirm--> active --(another timetable of this user is activated)--> archived
    draft --Keep Current-------> declined      (the user saw the version and kept theirs)
    draft --Cancel-------------> cancelled
At most one `active` timetable per user (unique partial index). Archived timetables are the version history.
`superseded` is the Phase 06 name of `archived` and is still accepted when reading old records.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

from database import OwnedModel

TimetableStatus = Literal["draft", "active", "archived", "superseded", "declined", "cancelled"]
EDITABLE_FIELDS = ("subject", "room", "faculty")  # times and days come from the official timetable


class SessionRecord(BaseModel):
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
    consolidated: bool = False
    merge_evidence: str = "none"
    source_pages: list[int]
    confidence: float
    warnings: list[str] = []
    original: dict = {}  # field -> value as extracted, for every field the user edited


class MatchRecord(BaseModel):
    kind: Literal["student", "faculty"]
    keys: list[str]  # section ids, or faculty identity keys
    labels: list[str]
    status: str  # the matcher's outcome when the draft was made: matched | needs_confirmation
    method: Optional[str] = None
    chosen_by_user: bool = False  # the user picked among candidates
    query: str
    evidence: list[str] = []
    warnings: list[str] = []


class UserTimetableDoc(OwnedModel):
    role: Literal["student", "faculty"]
    status: TimetableStatus = "draft"
    upload_id: str
    extraction_id: str
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None
    institution: Optional[str] = None
    days: list[str]
    match: MatchRecord
    sessions: list[SessionRecord]
    edited: bool = False
    confirmed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    superseded_at: Optional[datetime] = None
    # ---- Phase 07: version metadata of the source document and the version history links
    filename: Optional[str] = None
    sha256: Optional[str] = None
    content_fingerprint: Optional[str] = None  # of the whole document
    personal_fingerprint: Optional[str] = None  # of this user's classes
    uploaded_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    archived_reason: Optional[str] = None  # replaced | semester_switch | older_restored | unknown_replaced
    replaced_by: Optional[str] = None
    replaces: Optional[str] = None
    declined_at: Optional[datetime] = None
    detection: Optional[str] = None  # how this document related to the active timetable when it was made


class FacultyAliasDoc(OwnedModel):
    alias_key: str  # faculty identity key "<normalised name>|<DEPT>" confirmed by this teacher
    label: str  # as printed, e.g. "Dr.Rab Nawaz(CS)"
    source_timetable_id: Optional[str] = None
