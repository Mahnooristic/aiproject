"""Module 9: timetable understanding — cells become lectures.

* The fields of a cell (subject, room, teacher) are separated by their vertical position and font, as the
  aSc layout prints them (subject at the top, room in the middle, teacher at the bottom); patterns confirm
  which part is the room and which the teacher when a field is missing.
* Class types: a session named as a lab ("-Lab") is a LAB; a lecture marked "(2Hrs)" or printed in a merged
  cell is EXTENDED; otherwise LECTURE.
* Lab grouping: a lab in one merged cell over two slots is ONE record (evidence: merged cell). Two separate
  adjacent cells are consolidated only when subject, room and teacher are identical, both are labs and the
  slots are contiguous (slots either side of the break are never contiguous). Nothing else is combined.
* Missing values stay None and lower the confidence; nothing is invented.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Optional

from ..models import ClassType, MergeEvidence
from .layout import Cell, PageGrid
from .models import FreePeriod, Lecture
from .normalize import (clean_text, hhmm, is_lab, looks_like_faculty, looks_like_room, normalize_room, parse_faculty,
                        split_annotations)
from .sources import TextLine


_TITLE_START = re.compile(r"^(?:Dr|Prof|Mr|Ms|Mrs|Miss|Engr)\.?\s+[A-Z]|^(?:Dr|Prof|Mr|Ms|Mrs|Engr)\.[A-Z]")


@dataclass
class Fields:
    subject: Optional[str]
    room: Optional[str]
    faculty: Optional[str]
    ambiguous: bool = False


def _visual_rows(lines: list[TextLine]) -> list[list[TextLine]]:
    rows: list[list[TextLine]] = []
    for ln in sorted(lines, key=lambda t: (t.cy, t.x0)):
        h = max(ln.y1 - ln.y0, 1)
        if rows and abs(rows[-1][0].cy - ln.cy) < 0.45 * h:
            rows[-1].append(ln)
        else:
            rows.append([ln])
    return [sorted(r, key=lambda t: t.x0) for r in rows]


def fields_from_lines(lines: list[TextLine], digital: bool) -> Fields:
    rows = _visual_rows(lines)
    if not rows:
        return Fields(None, None, None)
    groups: list[list[list[TextLine]]] = [[rows[0]]]
    for prev, row in zip(rows, rows[1:]):
        p, r = prev[0], row[0]
        h = min(p.y1 - p.y0, r.y1 - r.y0)
        gap = r.y0 - max(t.y1 for t in prev)
        # fields are separate text blocks: a visible gap or a font change. Digital PDF line boxes include the
        # line spacing (wrapped lines touch); OCR boxes hug the glyphs, so wrapped lines are ~0.5 line apart and
        # fields 3+ lines apart.
        size_change = digital and abs(p.size - r.size) > 0.3
        if gap > (max(2.0, 0.3 * h) if digital else 1.0 * h) or size_change:
            groups.append([row])
        else:
            groups[-1].append(row)
    # Compact layouts print the teacher on the line right below the subject in the same font: a line that
    # starts with an academic title always begins the teacher field (subject lines never start with "Dr.").
    split: list[list[list[TextLine]]] = []
    for g in groups:
        cur: list[list[TextLine]] = []
        for row in g:
            if cur and _TITLE_START.match(" ".join(t.text for t in row)):
                split.append(cur)
                cur = []
            cur.append(row)
        split.append(cur)
    texts = [clean_text(" ".join(" ".join(t.text for t in row) for row in g)) for g in split if g]
    return assign(texts)


def assign(parts: list[str]) -> Fields:
    """Subject first; then room and teacher, by position and confirmed by patterns."""
    parts = [p for p in (clean_text(x) for x in parts) if p]
    if not parts:
        return Fields(None, None, None)
    subject, rest = parts[0], parts[1:]
    room = faculty = None
    ambiguous = False
    if len(rest) >= 2:
        room, faculty = " ".join(rest[:-1]), rest[-1]
        if looks_like_faculty(room) and looks_like_room(faculty):
            room, faculty, ambiguous = faculty, room, True
    elif len(rest) == 1:
        p = rest[0]
        if looks_like_room(p) and not looks_like_faculty(p):
            room = p
        elif looks_like_faculty(p):
            faculty = p
        else:
            faculty, ambiguous = p, True
    return Fields(subject, normalize_room(room) if room else None, faculty, ambiguous)


_ROMAN_TAIL = re.compile(r"-(l{1,3}|Il|lI|l1|1l)$")


def ocr_fix_fields(f: Fields) -> Fields:
    """Corrections for letter confusions tesseract makes in this kind of text, applied to OCR output only:
    a course number '-ll' is the roman numeral '-II'; in a teacher's name every word is capitalised, so a word
    starting with a lowercase 'l' is an 'I' (lram -> Iram), 'UI' is the name particle 'Ul', and an unclosed
    department bracket is closed."""
    subject = _ROMAN_TAIL.sub(lambda m: "-" + "I" * len(m.group(1)), f.subject) if f.subject else f.subject
    faculty = f.faculty
    if faculty:
        words = [("I" + w[1:]) if re.match(r"^l[a-z]", w) else ("Ul" if w == "UI" else w) for w in faculty.split()]
        faculty = " ".join(words)
        if faculty.count("(") > faculty.count(")"):
            faculty = faculty.rstrip() + ")"
        # "(CSs)": the last capital echoed as a lowercase letter
        faculty = re.sub(r"\(([A-Z]{2,})([a-z])\)", lambda m: f"({m.group(1)})" if m.group(2) == m.group(1)[-1].lower()
                         else m.group(0), faculty)
    room = f.room
    # "cSs-5", "CcS-3": a mixed-case echo of the CS room prefix (rooms are printed in capitals)
    if room:
        m = re.match(r"^([A-Za-z]{2,4})(\s*-\s*\d+.*)$", room)
        if m and m.group(1) != m.group(1).upper() and set(m.group(1).lower()) == {"c", "s"}:
            room = "CS" + m.group(2).replace(" ", "")
    # a lab title wrapped onto a second line ("Programming / Fundamentals-Lab") gets grouped with the room by
    # spacing alone: the "...-Lab" words belong to the subject when what follows is a room
    m = re.match(r"^(.*?-Lab)\s+(.+)$", room or "")
    if subject and m and looks_like_room(m.group(2)) and not is_lab(subject):
        subject, room = f"{subject} {m.group(1)}", normalize_room(m.group(2))
    return Fields(subject, room, faculty, f.ambiguous)


def incomplete(f: Fields) -> bool:
    """A COMSATS-style cell has subject, room and teacher; OCR that lost one of them is worth a second read."""
    return not f.subject or f.room is None or f.faculty is None or looks_like_room(f.subject)


def better(a: Fields, b: Fields) -> Fields:
    score = lambda f: (sum(x is not None for x in (f.subject, f.room, f.faculty))  # noqa: E731
                       - (2 if f.subject and looks_like_room(f.subject) else 0) - (1 if f.ambiguous else 0))
    return b if score(b) > score(a) else a


def _similar(a, b, fuzzy: bool) -> bool:
    if a == b:
        return True
    if not fuzzy or a is None or b is None:
        return False
    import difflib

    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.85


def lecture_id(section_id: str, day: str, start: int, subject_raw: str) -> str:
    return hashlib.sha1(f"{section_id}|{day}|{start}|{subject_raw}".encode()).hexdigest()[:16]


def cell_lecture(cell: Cell, fields: Fields, section_id: str, page: int, base_conf: float) -> Optional[Lecture]:
    if not fields.subject:
        return None
    slots = [c for c in cell.columns if c.is_slot]
    if not slots:
        return None
    warnings = []
    if any(c.is_break for c in cell.columns):
        warnings.append("cell extends into the break column")
    subject, notes = split_annotations(fields.subject)
    lab = is_lab(fields.subject)
    merged = len(slots) > 1
    if lab:
        ctype = ClassType.LAB
    elif merged or "2Hrs" in notes:
        ctype = ClassType.EXTENDED
    else:
        ctype = ClassType.LECTURE
    conf = base_conf
    if "2Hrs" in notes and not merged:
        warnings.append("marked as a 2-hour class; the printed slot time is used (the timetable's "
                        "'Break/2Hrs Class' column may extend it)")
        conf -= 0.05
    if fields.room is None:
        warnings.append("no room printed")
        conf -= 0.1
    if fields.faculty is None:
        warnings.append("no teacher printed")
        conf -= 0.1
    if fields.ambiguous:
        warnings.append("room / teacher order was inferred")
        conf -= 0.1
    start, end = min(c.start for c in slots), max(c.end for c in slots)
    return Lecture(
        id=lecture_id(section_id, cell.day, start, fields.subject), section_id=section_id, day=cell.day,
        start=hhmm(start), end=hhmm(end), slot_indices=[c.slot_index for c in slots], subject=subject,
        subject_raw=fields.subject, annotations=notes, faculty=parse_faculty(fields.faculty) if fields.faculty else None,
        room=fields.room, class_type=ctype, merge_evidence=MergeEvidence.MERGED_CELL if merged else MergeEvidence.NONE,
        source_page=page, source_cells=[[round(cell.x0, 1), round(cell.y0, 1), round(cell.x1, 1), round(cell.y1, 1)]],
        confidence=round(max(0.0, min(1.0, conf)), 3), warnings=warnings)


def consolidate(lectures: list[Lecture], fuzzy: bool = False) -> tuple[list[Lecture], int]:
    """Joins a lab split over two adjacent cells with identical subject, room and teacher. Returns (lectures, joins).
    `fuzzy` (OCR input only) accepts texts that differ by a misread letter or two (≥ 85 % similar); the text of
    the more confident cell is kept and the record carries a warning."""
    out: list[Lecture] = []
    joins = 0
    for lec in sorted(lectures, key=lambda x: (x.day, x.start)):
        prev = out[-1] if out else None
        same = (prev is not None and prev.day == lec.day and prev.end == lec.start
                and _similar(prev.subject_raw, lec.subject_raw, fuzzy) and _similar(prev.room, lec.room, fuzzy)
                and _similar(prev.faculty.raw if prev.faculty else None, lec.faculty.raw if lec.faculty else None, fuzzy))
        if same and prev.class_type == ClassType.LAB and lec.class_type == ClassType.LAB:
            slots = prev.slot_indices + lec.slot_indices
            warnings = sorted(set(prev.warnings + lec.warnings))
            exact = (prev.subject_raw, prev.room, prev.faculty) == (lec.subject_raw, lec.room, lec.faculty)
            if not exact:
                warnings.append("joined with the next cell although the OCR text differs slightly")
                if lec.confidence > prev.confidence:
                    prev = prev.model_copy(update={k: getattr(lec, k) for k in ("subject", "subject_raw", "room", "faculty")})
            if len(slots) > 2:
                warnings.append(f"a lab over {len(slots)} consecutive slots")
            out[-1] = prev.model_copy(update={
                "end": lec.end, "slot_indices": slots, "merge_evidence": MergeEvidence.IDENTICAL_ADJACENT,
                "source_cells": prev.source_cells + lec.source_cells,
                "confidence": round(min(prev.confidence, lec.confidence) - 0.03, 3), "warnings": warnings})
            joins += 1
        else:
            if same:  # identical adjacent lectures that are not labs: kept apart, flagged
                lec = lec.model_copy(update={"warnings": lec.warnings + ["same lecture also in the previous slot"]})
            out.append(lec)
    order = {d: i for i, d in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])}
    out.sort(key=lambda x: (order.get(x.day, 9), x.start))
    return out, joins


def free_periods(grid: PageGrid, lectures: list[Lecture]) -> list[FreePeriod]:
    taken = {(lec.day, i) for lec in lectures for i in lec.slot_indices}
    return [FreePeriod(day=row.day, slot_index=c.slot_index, start=hhmm(c.start), end=hhmm(c.end))
            for row in grid.rows for c in grid.slot_columns if (row.day, c.slot_index) not in taken]
