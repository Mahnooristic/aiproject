"""Modules 10 (faculty extraction), 11 (student section extraction) and 12 (data normalisation)."""
from __future__ import annotations

import re
from typing import Optional

from .models import Faculty

# "(2Hrs)", "(2 Hrs.)", "(2H)", "-2Hrs", "(2Cr)", "(2 CR)", "-2Cr": contact-hour / credit annotations on subjects
_ANNOTATION = re.compile(r"[\s\-]*\(?\s*(\d(?:\.\d)?)\s*(hours?|hrs?|h|credits?|cr)\.?\s*\)?(?=$|[\s/\-)])", re.I)
_LAB = re.compile(r"(?:^|[\s\-/(])lab(?:oratory)?(?![a-z])", re.I)
_TITLE = re.compile(r"\b(Dr|Prof|Mr|Ms|Mrs|Miss|Engr|Sir)\.\s*", re.I)
_DEPT = re.compile(r"^(?P<name>.*?)\s*\(\s*(?P<dept>[A-Za-z&./ ]{1,12}?)\s*\)\s*$")
# Department codes printed after teacher names in this kind of timetable. A code printed WITHOUT brackets
# ("Nazish Malik HUM", "Sadia Yaseen cs") is only split off when it is one of these.
DEPARTMENT_CODES = frozenset({"CS", "SE", "MS", "ES", "HUM", "BTY", "MTH", "MATH", "PHY", "CHEM", "ENG", "EE"})

_ROOM = re.compile(r"(?i)\b(?:lab|room|hall|auditorium|theat(?:er|re))\b|^[A-Z]{1,5}\s?(?:LAB)?\s?-\s?\d{1,3}\b|"
                   r"^R\s?-?\d{1,3}\b|\(admin\)|^(?:CS|SE|EE|ES)\s?\d{1,3}$")
_FACULTY = re.compile(r"^(?:Dr|Prof|Mr|Ms|Mrs|Miss|Engr|Sir)\.?\s?[A-Z]|[A-Za-z.]\s?\(\s?[A-Za-z&]{1,6}\s?\)\s*$")

# Section headings: "BCS-FA26-1A", "BSE-SP26-2(25)", "BBA-SP26-2 (21)", "BAG-FA23-7 Agro(10)", "BAG-FA23- 7 Soil S(10)"
_SECTION = re.compile(r"^\s*(?P<prog>[A-Z]{2,6})\s*-\s*(?P<term>FA|SP|SU)\s*(?P<yy>\d{2})\s*-\s*(?P<num>\d{1,2})"
                      r"(?P<letter>[A-Z])?(?:\s+(?P<group>[A-Za-z][A-Za-z .]*?))?\s*(?:\(\s*(?P<count>\d{1,4})\s*\))?\s*$")


def clean_text(s: str) -> str:
    return " ".join(s.split())


def split_annotations(subject_raw: str) -> tuple[str, list[str]]:
    """'Computer Networks(2Hrs)' -> ('Computer Networks', ['2Hrs']); the raw text is kept separately."""
    notes = []

    def repl(m: re.Match) -> str:
        unit = "Hrs" if m.group(2).lower().startswith("h") else "Cr"
        notes.append(f"{m.group(1)}{unit}")
        return ""

    cleaned = _ANNOTATION.sub(repl, subject_raw)
    cleaned = re.sub(r"\s*/\s*", "/", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)
    cleaned = clean_text(cleaned).strip(" -")
    return (cleaned or clean_text(subject_raw)), notes


def is_lab(subject_raw: str) -> bool:
    """A laboratory session is named as one ('...-Lab', '... Lab', '...EGaPB-Lab'); the room alone does not decide."""
    return bool(_LAB.search(subject_raw))


def looks_like_room(s: str) -> bool:
    return bool(_ROOM.search(s.strip()))


def looks_like_faculty(s: str) -> bool:
    return bool(_FACULTY.search(s.strip()))


def normalize_room(s: str) -> str:
    s = clean_text(s)
    s = re.sub(r"\s*-\s*", "-", s)
    return s


def parse_faculty(raw: str) -> Faculty:
    raw = clean_text(raw)
    m = _DEPT.match(raw)
    name, dept = (m.group("name"), m.group("dept")) if m else (raw, None)
    if dept is None:
        words = raw.split()
        if len(words) >= 3 and words[-1].upper() in DEPARTMENT_CODES:
            name, dept = " ".join(words[:-1]), words[-1]
    name = _TITLE.sub(lambda t: t.group(1).capitalize() + ". ", name)
    name = clean_text(name.replace(" .", "."))
    return Faculty(name=name, department=clean_text(dept).upper() if dept else None, raw=raw)


def parse_section(heading: str) -> Optional[dict]:
    m = _SECTION.match(clean_text(heading))
    if not m:
        return None
    group = clean_text(m.group("group") or "") or None
    base = f"{m.group('prog')}-{m.group('term')}{m.group('yy')}-{int(m.group('num'))}{m.group('letter') or ''}"
    return {"section_id": base + (f" {group}" if group else ""), "program": m.group("prog"),
            "batch": f"{m.group('term')}{m.group('yy')}", "semester_number": int(m.group("num")),
            "section_letter": m.group("letter"), "group_label": group,
            "enrollment": int(m.group("count")) if m.group("count") else None}


# Class names of other universities: "BSCS 3rd Semester Section B", "BS Physics 3rd Semester, Section B", "BSSE-5A"
_CLASS_NAME = re.compile(
    r"\b(?:(?:BS|B\.?Sc|BE|BA|B\.?Com|BBA|BSc|MS|M\.?Sc|MBA|M\.?Phil|ADP|LLB|DVM|Pharm-?D)\b|BS[A-Z]{2,4}\b)"
    r"(?=.*(?:\bsem(?:ester)?\b|\bsection\b|\bsec\b|\d\s?-?\s?[A-Z]?\b)).*", re.I)
_SECTION_ONLY = re.compile(r"\b(?:section\s*[:\-]?\s*[A-Z0-9]{1,3}|class\s*[:\-]\s*[A-Z0-9][A-Z0-9 \-]{0,20})$", re.I)


def class_label(texts: list[str]) -> Optional[str]:
    """How a timetable that does not use COMSATS section ids names the class, exactly as printed, or None."""
    for pattern in (_CLASS_NAME, _SECTION_ONLY):
        for text in texts:
            if m := pattern.search(clean_text(text)):
                return m.group(0).strip(" ,;:-")[:80]
    return None


def find_section(text: str) -> Optional[str]:
    """The section heading inside a line with stray OCR tokens around it ('@ BCS-FA26-1A eee' -> 'BCS-FA26-1A')."""
    words = [w.strip(".,;:'\"`~_") for w in clean_text(text).split()]
    words = [w for w in words if w]
    for i in range(len(words)):
        for j in range(len(words), i, -1):
            cand = " ".join(words[i:j])
            info = parse_section(cand)
            # a group label is printed capitalised ("Agro", "Soil S"); lowercase tails are OCR noise ("eee")
            if info and (info["group_label"] is None or info["group_label"][0].isupper()):
                return cand
    return None


def hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
