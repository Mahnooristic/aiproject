"""Builds a personal timetable (sessions) from the shared extraction for ONE user's matched section / names.

A lab over two slots is already one record in the extraction and stays one session here. For a teacher, the
same class taught to several sections at the same time (same day, time, subject and room) is one session that
lists those sections.
"""
from __future__ import annotations

import hashlib
from typing import Optional

from ai_engine.extraction.models import DAYS, ExtractionResult, Lecture
from ai_engine.models import ClassType, EngineModel, MergeEvidence

from .faculty import group_by_key


class PersonalSession(EngineModel):
    id: str
    day: str
    start: str
    end: str
    slot_indices: list[int]
    subject: str
    annotations: list[str] = []
    room: Optional[str] = None  # None: not printed (never invented)
    faculty: Optional[str] = None  # None: not printed
    faculty_department: Optional[str] = None
    class_type: ClassType
    sections: list[str]
    consolidated: bool = False  # a lab / class over consecutive slots recorded as one session
    merge_evidence: MergeEvidence = MergeEvidence.NONE
    source_pages: list[int]
    confidence: float
    warnings: list[str] = []


def _sid(day: str, start: str, sections: list[str], subject: str) -> str:
    return hashlib.sha1(f"{day}|{start}|{','.join(sections)}|{subject}".encode()).hexdigest()[:16]


def _session(x: Lecture, sections: list[str], pages: list[int]) -> PersonalSession:
    return PersonalSession(
        id=_sid(x.day, x.start, sections, x.subject), day=x.day, start=x.start, end=x.end,
        slot_indices=list(x.slot_indices), subject=x.subject, annotations=list(x.annotations), room=x.room,
        faculty=x.faculty.name if x.faculty else None, faculty_department=x.faculty.department if x.faculty else None,
        class_type=x.class_type, sections=sections, consolidated=len(x.slot_indices) > 1,
        merge_evidence=x.merge_evidence, source_pages=pages, confidence=x.confidence, warnings=list(x.warnings))


def _order(sessions: list[PersonalSession]) -> list[PersonalSession]:
    rank = {d: i for i, d in enumerate(DAYS)}
    return sorted(sessions, key=lambda s: (rank.get(s.day, 9), s.start, s.subject))


def student_sessions(result: ExtractionResult, section_id: str) -> list[PersonalSession]:
    sec = next((s for s in result.sections if s.section_id == section_id), None)
    if sec is None:
        raise KeyError(section_id)
    return _order([_session(x, [sec.section_id], [sec.source_page]) for x in sec.lectures])


def faculty_sessions(result: ExtractionResult, keys: list[str]) -> list[PersonalSession]:
    grouped = group_by_key(result)
    combined: dict[tuple, list] = {}
    for key in dict.fromkeys(keys):
        for sec, x in grouped.get(key, []):
            k = (x.day, x.start, x.end, x.subject.lower(), (x.room or "").lower())
            combined.setdefault(k, []).append((sec, x))
    out = []
    for items in combined.values():
        first = items[0][1]
        sections = sorted({s.section_id for s, _ in items})
        pages = sorted({s.source_page for s, _ in items})
        sess = _session(first, sections, pages)
        if len(sections) > 1:
            sess.warnings = sorted(set(sess.warnings) | {f"taught to {len(sections)} sections together"})
        sess.confidence = min(x.confidence for _, x in items)
        out.append(sess)
    clashes = _clashes(out)
    for s in out:
        if s.id in clashes:
            s.warnings = sorted(set(s.warnings) | {"overlaps another class in this timetable"})
    return _order(out)


def _clashes(sessions: list[PersonalSession]) -> set[str]:
    bad = set()
    for i, a in enumerate(sessions):
        for b in sessions[i + 1:]:
            if a.day == b.day and a.start < b.end and b.start < a.end:
                bad |= {a.id, b.id}
    return bad


def weekly(sessions: list[PersonalSession], days: list[str]) -> list[dict]:
    """[{day, sessions}] for every timetable day, empty days included."""
    return [{"day": d, "sessions": [s for s in sessions if s.day == d]} for d in days]
