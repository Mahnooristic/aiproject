"""Pipeline steps 6-8: university timetable indicators, semester/version, batches/sections.

All detectors are deterministic regular expressions and word lists so every decision can be explained
("found 5 weekdays, 7 time slots ...") and unit-tested. They are deliberately not specific to COMSATS:
weekday/time/subject/room/faculty indicators apply to any university timetable; the CUI section format is
one of several section patterns.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_ABBR = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "thu": "thursday",
         "thur": "thursday", "thurs": "thursday", "fri": "friday", "sat": "saturday", "sun": "sunday"}

_T = r"(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[AaPp]\.?\s?[Mm]\.?)?"
_AP = r"\s*[AaPp]\.?\s?[Mm]\b\.?"
_DASH = r"(?:-|\u2010|\u2011|\u2012|–|—|\u2212|to|~)"
# Inside a RANGE the other ways of printing a time are unambiguous too: "8.30-10.00", "0830-1000", "8-9 AM".
_TR = rf"(?:[01]?\d|2[0-3])[:.][0-5]\d(?:{_AP})?|(?:[01]\d|2[0-3])[0-5]\d(?=\s*{_DASH}\s*\d{{4}}(?!\d))"
TIME_RANGE = re.compile(rf"(?<![\d:.])({_TR}|(?:1[0-2]|0?[1-9])(?:{_AP}|(?=\s*{_DASH}\s*(?:1[0-2]|0?[1-9]){_AP})))"
                        rf"\s*{_DASH}\s*((?:[01]?\d|2[0-3])[:.][0-5]\d(?:{_AP})?|(?:[01]\d|2[0-3])[0-5]\d|"
                        rf"(?:1[0-2]|0?[1-9]){_AP})(?![\d:])", re.I)
SINGLE_TIME = re.compile(rf"(?<![\d:])({_T})(?![\d:])")

SUBJECT_TERMS = [
    "programming", "calculus", "english", "physics", "chemistry", "mathematics", "statistics", "probability",
    "algebra", "economics", "accounting", "finance", "management", "marketing", "sociology", "psychology",
    "islamic", "ethics", "pakistan studies", "ict", "computing", "database", "network", "operating system",
    "software", "engineering", "biology", "biotechnology", "microbiology", "botany", "zoology", "agriculture",
    "agronomy", "entomology", "soil", "environmental", "communication", "writing", "literature", "linguistics",
    "discrete", "data structures", "algorithm", "artificial intelligence", "machine learning", "compiler",
    "automata", "digital logic", "circuit", "electronics", "signals", "thermodynamics", "mechanics", "numerical",
    "differential equations", "linear algebra", "quantitative", "fundamentals", "introduction to", "principles of",
    "functional english", "web", "graphics", "human resource", "business", "law", "genetics", "anatomy",
    "computer", "information", "security", "system", "analysis", "design", "theory", "applied", "intelligence",
    "physiology", "pharmacology", "philosophy", "history", "geography", "political science", "education",
    "pathology", "horticulture", "crop", "livestock", "pedagogy", "curriculum", "teaching", "research methods",
    "grammar", "poetry", "novel", "drama", "phonetics", "morphology", "sports", "physical education",
]
# plural forms count too ("Computer Networks", "Operating Systems")
_SUBJECT_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in SUBJECT_TERMS) + r")(?:e?s)?\b", re.I)
_COURSE_CODE = re.compile(r"\b([A-Z]{2,4})[- ]?(\d{3,4})[A-Z]?\b")
_NOT_COURSE = {"ISBN", "INV", "PO", "TEL", "NO", "NTN", "PSID", "REF", "ACC", "AC", "CNIC", "FAX", "PIN", "IBAN",
               "PAGE", "TAX", "VAT", "GST", "QTY", "SKU", "ID"}
_ROOM = re.compile(r"\b(?:room|rm|lab|laboratory|hall|lecture\s+theat(?:er|re)|auditorium|class\s?room)\b\s*[-#:.]?\s*"
                   r"[A-Z0-9]{0,4}|\b[A-Z]{2,3}\s?(?:LAB)?-\d{1,2}\b", re.I)
# "Dr. Rab Nawaz", "Prof Ali" and the "Name (Dept)" form timetables use: "Hina Javed(CS)", "Talha(Mth)"
_FACULTY = re.compile(r"\b(?:Dr|Prof|Mr|Ms|Mrs|Miss|Engr|Sir)\.?\s?[A-Z][a-z]+|"
                      r"\b[A-Z][a-z]{2,}(?:\s[A-Z][a-z]{2,})?\s?\([A-Z][A-Za-z]{1,4}\)")
_UNIVERSITY = re.compile(r"\b(universit(?:y|ies)|comsats|cui|campus|institute|college|school of|department of|"
                         r"faculty of)\b", re.I)
_TIMETABLE_STRONG = re.compile(r"\b(time\s?-?\s?table|class\s+schedule|course\s+schedule|weekly\s+schedule|"
                               r"lecture\s+schedule|routine)\b", re.I)

# Sections: "BCS-FA26-1A", "BSE-SP26-2(25)", "BAG-FA23- 7"; generic "Section A", "BSCS 3rd semester B"
_CUI_SECTION = re.compile(r"\b([A-Z]{2,5})\s?-\s?(FA|SP|SU)\s?(\d{2})\s?-\s?(\d{1,2})\s?([A-Z])?(?![a-z])")
_GENERIC_SECTION = re.compile(r"\bsection\s*[:\-]?\s*([A-Z])\b|\b(BS[A-Z]{0,4}|BBA|MBA|MS[A-Z]{0,3})\s*[-–]?\s*"
                              r"(\d{1,2})\s*(?:st|nd|rd|th)?\s+(?:semester|sem)\b", re.I)
_REG_NO = re.compile(r"\b(FA|SP)\d{2}-[A-Z]{2,5}-\d{3}\b")

_SEMESTER = re.compile(r"\b(fall|spring|summer|autumn|winter)[\s\-_']*(20\d{2})\b", re.I)
_VERSION = [
    re.compile(r"(?:revised|revision|rev\.?|version|ver\.?)\s*[:\-]?\s*'?\s*\(?\s*R?V?\s*-?\s*(\d{1,2})\b", re.I),
    re.compile(r"(?<![A-Za-z])R?V\s*-\s*(\d{1,2})\b"),
]
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                       "dec"], 1)}
_DATE = re.compile(r"\b(\d{1,2})[-\s/](jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[-\s/,]*(20\d{2})\b",
                   re.I)
_ISO_DATE = re.compile(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")


def _minutes(t: str) -> tuple[int, Optional[str]]:
    m = re.match(r"(\d{1,2})[:.]?(\d{2})?\s*([AaPp])?", t.strip())
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    return h * 60 + mi, (m.group(3) or "").lower() or None


def _to24(mins: int, ampm: Optional[str]) -> int:
    h, mi = divmod(mins, 60)
    if ampm == "p" and h < 12:
        h += 12
    if ampm == "a" and h == 12:
        h = 0
    return h * 60 + mi


def school_time(t: str) -> int:
    """A printed start time as minutes since midnight. Without AM/PM, 1:00-5:59 is the afternoon: no class starts
    in the night, and many timetables print the slots after the break as "1:30", "3:00"."""
    mins, ap = _minutes(t)
    v = _to24(mins, ap)
    return v + 12 * 60 if ap is None and 60 <= v < 6 * 60 else v


def parse_time_range(a: str, b: str) -> Optional[tuple[int, int]]:
    """'8:30', '10:00 AM' -> (510, 600). AM/PM of one side is inferred from the other. None if implausible."""
    (sa, pa), (sb, pb) = _minutes(a), _minutes(b)
    if pa is None and pb is not None:
        # "8:30 - 10:00 AM", "1:00 - 1:30 PM", "11:30 - 1:00 PM" (start before noon)
        # and 12 comes after 11: "11:00 - 12:30 PM" starts at 11 in the morning
        same_half = sa // 60 == 12 or (sa // 60 <= sb // 60 and sb // 60 != 12)
        pa = pb if same_half else ("a" if pb == "p" else pb)
    if pb is None and pa is not None:
        same_half = sb // 60 >= sa // 60 and (sb // 60 != 12 or sa // 60 == 12)
        pb = pa if same_half else ("p" if pa == "a" else pa)
    start, end = _to24(sa, pa), _to24(sb, pb)
    if pa is None and pb is None and re.search("[:.]", a) and 60 <= start < 6 * 60 and end > start:
        start, end = start + 12 * 60, end + 12 * 60  # "1:30-3:00" after the break (see school_time)
    if pa is None and pb is None and end <= start and end + 12 * 60 > start:
        end += 12 * 60  # "11:30-1:00" written on a 12-hour clock
    dur = end - start
    if not (15 <= dur <= 360) or not (6 * 60 <= start <= 22 * 60):
        return None
    return start, end


@dataclass
class Indicators:
    weekdays: set[str] = field(default_factory=set)
    time_ranges: set[tuple[int, int]] = field(default_factory=set)
    single_times: set[int] = field(default_factory=set)
    subjects: set[str] = field(default_factory=set)
    course_codes: set[str] = field(default_factory=set)
    rooms: set[str] = field(default_factory=set)
    faculty: set[str] = field(default_factory=set)
    university_terms: set[str] = field(default_factory=set)
    timetable_terms: set[str] = field(default_factory=set)
    sections: set[str] = field(default_factory=set)
    programs: set[str] = field(default_factory=set)
    batches: set[str] = field(default_factory=set)
    registration_numbers: set[str] = field(default_factory=set)

    @property
    def time_slots(self) -> int:
        """Distinct class time slots: ranges, or single start times on a timetable axis."""
        return max(len(self.time_ranges), len(self.single_times) // 2 if not self.time_ranges else 0)


def weekday_of(word: str, short_token: bool) -> Optional[str]:
    w = word.lower().strip(".,:;()[]{}|/\\-_'\"")
    if w in WEEKDAYS:
        return w
    if w[::-1] in WEEKDAYS:  # rotated labels extracted right-to-left ("yadnoM")
        return w[::-1]
    if short_token and w in _ABBR and word[:1].isupper():
        return _ABBR[w]
    return None


def detect(lines: Iterable[str]) -> Indicators:
    ind = Indicators()
    text_parts = []
    for line in lines:
        text_parts.append(line)
        short = len(line) <= 15
        for word in re.split(r"[\s,/|]+", line):
            d = weekday_of(word, short) if word else None
            if d:
                ind.weekdays.add(d)
        for a, b in TIME_RANGE.findall(line):
            r = parse_time_range(a, b)
            if r:
                ind.time_ranges.add(r)
        if not TIME_RANGE.search(line):
            for t in SINGLE_TIME.findall(line):
                v = school_time(t)
                if 6 * 60 <= v <= 22 * 60:
                    ind.single_times.add(v)
    text = "\n".join(text_parts)
    ind.subjects = {m.lower() for m in _SUBJECT_RE.findall(text)}
    ind.course_codes = {f"{a}{b}" for a, b in _COURSE_CODE.findall(text) if a not in _NOT_COURSE}
    ind.rooms = {" ".join(m.upper().split()) for m in _ROOM.findall(text)}
    ind.faculty = {re.sub(r"\s|\(.*", "", m) for m in _FACULTY.findall(text)}
    ind.university_terms = {m.lower() for m in _UNIVERSITY.findall(text)}
    ind.timetable_terms = {re.sub(r"[\s-]", "", m.lower()) for m in _TIMETABLE_STRONG.findall(text)}
    for prog, term, yy, num, letter in _CUI_SECTION.findall(text):
        ind.sections.add(f"{prog}-{term}{yy}-{num}{letter}")
        ind.programs.add(prog)
        ind.batches.add(f"{term}{yy}")
    for m in _GENERIC_SECTION.finditer(text):
        if m.group(1):
            ind.sections.add(f"Section {m.group(1).upper()}")
        else:
            ind.sections.add(f"{m.group(2).upper()}-{m.group(3)}")
            ind.programs.add(m.group(2).upper())
    ind.registration_numbers = set(m.group(0) for m in _REG_NO.finditer(text))
    return ind


# ------------------------------------------------------------------ step 7: semester / version / date

def semester(text: str) -> Optional[str]:
    found = Counter(f"{s.capitalize()} {y}" for s, y in _SEMESTER.findall(text))
    return found.most_common(1)[0][0] if found else None


def version(text: str) -> Optional[int]:
    for rx in _VERSION:
        found = Counter(int(v) for v in rx.findall(text) if 0 < int(v) < 100)
        if found:
            return found.most_common(1)[0][0]
    return None


def version_from_filename(name: str) -> Optional[int]:
    m = re.search(r"(?:^|[^A-Za-z])(?:R?V|rev|version)[\s\-_.]*(\d{1,2})(?!\d)", name, re.I)
    return int(m.group(1)) if m else None


def document_date(text: str) -> Optional[str]:
    found: Counter = Counter()
    for d, mon, y in _DATE.findall(text):
        day, month = int(d), _MONTHS[mon[:3].lower()]
        if 1 <= day <= 31:
            found[f"{y}-{month:02d}-{day:02d}"] += 1
    for y, mo, d in _ISO_DATE.findall(text):
        found[f"{y}-{mo}-{d}"] += 1
    return found.most_common(1)[0][0] if found else None


_CAMPUSES = ["Islamabad", "Lahore", "Abbottabad", "Wah", "Attock", "Sahiwal", "Vehari", "Virtual"]


def institution(text: str) -> tuple[Optional[str], Optional[str]]:
    if re.search(r"\bCOMSATS\b|\bCUI\b", text):
        campus = next((c for c in _CAMPUSES if re.search(rf"\bCOMSATS\b[^\n]{{0,40}}\b{c}\b|\b{c}\b[^\n]{{0,20}}\bcampus\b",
                                                         text, re.I)), None)
        return "COMSATS University Islamabad", campus
    m = re.search(r"\b((?:[A-Z][A-Za-z&.]+\s){0,4}University(?:\s+of\s+(?:[A-Z][A-Za-z]+\s?){1,3})?)", text)
    return (" ".join(m.group(1).split()), None) if m else (None, None)


def title(lines: Iterable[str]) -> Optional[str]:
    """The heading that names the timetable: prefers a line that also carries the semester / revision."""
    best: tuple[int, int, Optional[str]] = (-1, 0, None)
    for i, line in enumerate(lines):
        if _TIMETABLE_STRONG.search(line) and 8 <= len(line) <= 140:
            rank = 2 * bool(_SEMESTER.search(line)) + bool(any(rx.search(line) for rx in _VERSION))
            if rank > best[0]:
                best = (rank, -i, " ".join(line.split()))
    return best[2]
