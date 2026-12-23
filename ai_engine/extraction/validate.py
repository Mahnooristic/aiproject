"""Module 13: deterministic validation of the extracted timetable (after the Pydantic schema checks)."""
from __future__ import annotations

from collections import Counter

from ..models import ClassType
from .models import ExtractionResult, TimetableValidation, ValidationIssue


def _m(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def validate(result: ExtractionResult) -> TimetableValidation:
    issues: list[ValidationIssue] = []

    def add(level, code, msg, section=None, page=None):
        issues.append(ValidationIssue(level=level, code=code, message=msg, section_id=section, page=page))

    slot_bounds = {(s.start, s.end) for s in result.slots if not s.is_break}
    starts = {s.start for s in result.slots if not s.is_break}
    ends = {s.end for s in result.slots if not s.is_break}
    breaks = [(_m(s.start), _m(s.end)) for s in result.slots if s.is_break]
    ids = Counter(lec.id for sec in result.sections for lec in sec.lectures)
    for dup, n in ids.items():
        if n > 1:
            add("error", "duplicate_lecture", f"lecture id {dup} appears {n} times")
    section_ids = Counter(sec.section_id for sec in result.sections)
    for sid, n in section_ids.items():
        if n > 1:
            add("warning", "duplicate_section", f"section {sid} appears on {n} pages")
    if not result.sections:
        add("error", "no_sections", "no timetable section was found")
    for sec in result.sections:
        if not sec.lectures:
            add("warning", "empty_section", f"{sec.section_id} has no lectures", sec.section_id, sec.source_page)
        by_day: dict[str, list] = {}
        for lec in sec.lectures:
            a, b = _m(lec.start), _m(lec.end)
            if a >= b:
                add("error", "bad_time", f"{lec.day} {lec.start}-{lec.end} {lec.subject}", sec.section_id, lec.source_page)
            if slot_bounds and (lec.start not in starts or lec.end not in ends):
                add("error", "off_grid", f"{lec.day} {lec.start}-{lec.end} does not match the printed slots",
                    sec.section_id, lec.source_page)
            if any(a < be and b > bs for bs, be in breaks):
                add("error", "crosses_break", f"{lec.day} {lec.start}-{lec.end} {lec.subject} runs through the break",
                    sec.section_id, lec.source_page)
            if sorted(lec.slot_indices) != list(range(min(lec.slot_indices), max(lec.slot_indices) + 1)):
                add("error", "non_consecutive", f"{lec.subject}: slots {lec.slot_indices}", sec.section_id, lec.source_page)
            if lec.class_type == ClassType.LAB and len(lec.slot_indices) > 2:
                add("warning", "long_lab", f"{lec.subject}: lab over {len(lec.slot_indices)} slots", sec.section_id,
                    lec.source_page)
            if lec.room is None:
                add("warning", "missing_room", f"{lec.day} {lec.start} {lec.subject}: no room", sec.section_id, lec.source_page)
            if lec.faculty is None:
                add("warning", "missing_faculty", f"{lec.day} {lec.start} {lec.subject}: no teacher", sec.section_id,
                    lec.source_page)
            by_day.setdefault(lec.day, []).append((a, b, lec))
        for day, items in by_day.items():
            items.sort(key=lambda x: x[0])
            for (a1, b1, l1), (a2, b2, l2) in zip(items, items[1:]):
                if a2 < b1:
                    add("error", "overlap", f"{day}: {l1.subject} {l1.start}-{l1.end} overlaps {l2.subject} "
                                            f"{l2.start}-{l2.end}", sec.section_id, l1.source_page)
    errors = sum(1 for i in issues if i.level == "error")
    return TimetableValidation(passed=errors == 0, errors=errors, warnings=len(issues) - errors, issues=issues[:500])
