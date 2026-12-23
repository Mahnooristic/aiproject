"""Pipeline steps 5 (document classification), 9 (confidence) and 10 (final decision).

The confidence is a sum of explainable evidence points (weekdays, time slots, the weekday × time table,
subjects, rooms, faculty, institution, the word "timetable", sections) minus a penalty when the document
reads like something else (assignment, book, invoice, fee challan, result card, exam date sheet, general
spreadsheet). A document is only VALID when the score is high AND the core timetable structure is present;
anything in between is UNCERTAIN and is never activated automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .extract import Document
from .indicators import Indicators
from .structure import TableFindings

VALID_THRESHOLD = 0.75
INVALID_THRESHOLD = 0.40

# category -> (label shown to the user, [(pattern, weight)], score that counts as certain, penalty weight)
NEGATIVE_CATEGORIES: dict[str, tuple[str, list[tuple[str, float]], float, float]] = {
    "assignment": ("an assignment", [
        (r"\bassignment\b", 2), (r"\bhome\s?work\b", 2), (r"\bsubmission\b|\bsubmit\b", 1), (r"\bdeadline\b", 1),
        (r"\btotal marks\b|\bmarks\b", 1), (r"\bquestion\s*(?:no\.?\s*)?\d|\bQ\s?\d\b", 1.5), (r"\binstructions\b", 0.5),
        (r"\bplagiari[sz]m\b", 1), (r"\bCLOs?\b", 0.5), (r"\bdue date\b", 1)], 4, 0.45),
    "book": ("a book or long document", [
        (r"\bchapter\b", 2), (r"\bISBN\b", 3), (r"\bpreface\b", 2), (r"\bcontents\b", 1), (r"\bedition\b", 1),
        (r"\bpublisher\b|\bpublished by\b", 1.5), (r"\bcopyright\b|©", 1), (r"\bbibliography\b|\breferences\b", 1),
        (r"\bindex\b", 0.5)], 4, 0.45),
    "invoice": ("an invoice", [
        (r"\binvoice\b", 3), (r"\bbill to\b", 2), (r"\bship to\b", 1.5), (r"\bsub-?total\b", 2),
        (r"\bsales tax\b|\bVAT\b|\bGST\b|\btax\b", 1), (r"\bamount due\b|\btotal due\b|\bbalance due\b", 2),
        (r"\bunit price\b|\bqty\b|\bquantity\b", 1.5), (r"\bpayment terms\b", 1.5)], 4, 0.5),
    "fee_challan": ("a fee challan", [
        (r"\bchallan\b", 3), (r"\bvoucher\b", 1.5), (r"\btuition fee\b|\bfees?\b", 1.5), (r"\bbank\b", 1),
        (r"\bbranch\b", 0.5), (r"\baccount\s*(?:no|number|#)|\bA/C\b", 1), (r"\bdeposit(?:or|ed)?\b", 1),
        (r"\blate (?:fee|payment)\b|\bfine\b", 1), (r"\bdue date\b", 1), (r"\bPSID\b|\b1\s?bill\b", 2),
        (r"\bbank copy\b|\bstudent copy\b|\buniversity copy\b", 2)], 4, 0.5),
    "result_card": ("a result card or transcript", [
        (r"\bresult\b", 2), (r"\bc?gpa\b", 2), (r"\bgrade\b", 1), (r"\bmarks obtained\b", 2),
        (r"\bcredit hours?\b", 1), (r"\btranscript\b", 3), (r"\bquality points\b", 2), (r"\bpercentage\b", 1),
        (r"\bpass(?:ed)?\b|\bfail(?:ed)?\b", 0.5)], 4, 0.45),
    "academic_calendar": ("an academic calendar", [
        (r"\bacademic calendar\b", 3), (r"\bcommencement of classes\b", 2), (r"\bholiday\b", 1),
        (r"\bwithdrawal\b", 1), (r"\bresult notification\b", 1.5), (r"\bsemester break\b|\bvacations?\b", 1)],
        4, 0.45),
    "exam_datesheet": ("an exam date sheet", [
        (r"\bdate\s?sheet\b", 3), (r"\bexaminations?\b|\bexams?\b", 1.5), (r"\binvigilat", 1.5),
        (r"\bmid[- ]?term\b|\bfinal[- ]?term\b|\bsessional\b", 1.5), (r"\bpaper\b", 0.5)], 4, 0.25),
}
_SHEET_HEADERS = re.compile(r"^(name|e-?mail|phone|mobile|price|quantity|qty|amount|total|product|region|sales|"
                            r"revenue|salary|id|city|address|symbol|open|close|high|low|volume|customer|item|cost|"
                            r"profit|month|year|category|status|country)$", re.I)


@dataclass
class Classification:
    document_type: str
    label: Optional[str]
    strength: float  # 0..1, how sure we are it is that non-timetable type
    penalty: float
    terms: list[str] = field(default_factory=list)


def classify(doc: Document, ind: Indicators, tables: TableFindings) -> Classification:
    text = doc.text
    best = Classification("timetable_candidate", None, 0.0, 0.0)
    for key, (label, patterns, certain, weight) in NEGATIVE_CATEGORIES.items():
        score, terms = 0.0, []
        for pat, w in patterns:
            m = re.search(pat, text, re.I)
            if m:
                score += w
                terms.append(m.group(0).strip().lower())
        strength = min(1.0, score / certain)
        if strength > best.strength:
            best = Classification(key, label, strength, weight * strength, terms)
    core = len(ind.weekdays) >= 3 and ind.time_slots >= 2
    if doc.kind in ("xlsx", "xls", "csv") and not core:
        headers = [t.text for p in doc.pages for t in p.tokens if t.y0 < 2]
        generic = [h for h in headers if _SHEET_HEADERS.match(h.strip())]
        numeric_ratio = doc.numeric_cells / doc.total_cells if doc.total_cells else 0
        strength = min(1.0, len(generic) / 2 + (0.6 if numeric_ratio > 0.3 else 0))
        if doc.total_cells == 0:
            return Classification("empty_spreadsheet", "an empty spreadsheet", 1.0, 0.5)
        if strength > best.strength:
            best = Classification("general_spreadsheet", "a general spreadsheet", strength, 0.3 * strength,
                                  [h.lower() for h in generic[:4]] or (["mostly numbers"] if numeric_ratio > 0.3 else []))
    if doc.kind in ("jpeg", "png"):
        words = len(text.split())
        if doc.ocr_available and words < 15:
            return Classification("image_without_text", "a photo or image without timetable text", 1.0, 0.6)
    if best.strength < 0.5 and not core and len(text.split()) > 150:
        return Classification("unrelated_document", "an unrelated document", 0.5, 0.0, [])
    return best


@dataclass
class Scored:
    confidence: float
    points: dict[str, float]


def score(ind: Indicators, tables: TableFindings, cls: Classification) -> Scored:
    w, t = len(ind.weekdays), ind.time_slots
    subj = len(ind.subjects) + len(ind.course_codes)
    p = {
        "weekdays": 0.20 if w >= 5 else 0.14 if w >= 3 else 0.04 if w >= 1 else 0.0,
        "time_slots": 0.20 if t >= 4 else 0.12 if t >= 2 else 0.04 if t >= 1 else 0.0,
        "table": 0.20 if tables.matrix_pages else 0.14 if tables.grid_time_axis_pages else
                 0.05 if tables.grid_pages else 0.0,
        "subjects": 0.10 if subj >= 5 else 0.06 if subj >= 2 else 0.0,
        "rooms": 0.06 if len(ind.rooms) >= 3 else 0.03 if ind.rooms else 0.0,
        "faculty": 0.05 if len(ind.faculty) >= 3 else 0.02 if ind.faculty else 0.0,
        "institution": 0.06 if ind.university_terms else 0.0,
        "timetable_word": 0.08 if ind.timetable_terms else 0.0,
        "sections": 0.05 if ind.sections else 0.0,
    }
    raw = sum(p.values())
    conf = max(0.0, min(1.0, raw - cls.penalty))
    if cls.penalty:
        p["penalty"] = -round(cls.penalty, 3)
    return Scored(round(conf, 3), p)


def _fmt_time(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def decide(doc: Document, ind: Indicators, tables: TableFindings, cls: Classification, s: Scored
           ) -> tuple[str, str, list[str]]:
    """Returns (decision, user-facing reason, evidence lines)."""
    w, t = len(ind.weekdays), ind.time_slots
    subj = len(ind.subjects) + len(ind.course_codes)
    evidence = []
    if ind.weekdays:
        evidence.append("Weekdays: " + ", ".join(d.capitalize() for d in
                                                 sorted(ind.weekdays, key=["monday", "tuesday", "wednesday", "thursday",
                                                                           "friday", "saturday", "sunday"].index)))
    if ind.time_ranges:
        ranges = sorted(ind.time_ranges)
        evidence.append(f"Class time slots: {len(ranges)} ("
                        + ", ".join(f"{_fmt_time(a)}–{_fmt_time(b)}" for a, b in ranges[:4])
                        + (" …" if len(ranges) > 4 else "") + ")")
    if tables.matrix_pages:
        evidence.append(f"Timetable table (weekdays × time slots) on {tables.matrix_pages} "
                        f"{'page' if tables.matrix_pages == 1 else 'pages'}")
    elif tables.grid_pages:
        evidence.append("A table grid was found, but not with weekdays and class times as its headings")
    if subj:
        evidence.append(f"Subjects / course codes: {subj}")
    if ind.rooms:
        evidence.append(f"Rooms / labs: {len(ind.rooms)}")
    if ind.sections:
        evidence.append(f"Sections: {len(ind.sections)}")
    if cls.label and cls.strength >= 0.5:
        evidence.append(f"Reads like {cls.label}" + (f" ({', '.join(cls.terms[:4])})" if cls.terms else ""))

    if doc.kind in ("jpeg", "png") and not doc.ocr_available:
        return "uncertain", ("Text recognition is not available on the server, so this image could not be "
                             "checked. Share the timetable as a PDF or try again later."), evidence
    if cls.document_type == "image_without_text" or (doc.kind in ("jpeg", "png") and not doc.text.strip()):
        return "invalid", ("Almost no text could be read from this image. If it is your timetable, share a sharper, "
                           "well-lit photo or the original PDF."), evidence
    if not doc.text.strip():
        return "invalid", "No readable text was found in this file.", evidence

    core = w >= 3 and t >= 2
    structure = tables.matrix_pages > 0 or tables.grid_time_axis_pages > 0 or (subj >= 3 and len(ind.rooms) >= 1)
    # A class timetable names its subjects/courses, or its teachers and rooms; a bus or meeting schedule does not.
    academic = subj >= 2 or (len(ind.faculty) >= 2 and len(ind.rooms) >= 2)
    if s.confidence >= VALID_THRESHOLD and core and structure and academic and cls.strength < 0.6:
        found = f"Found {w} weekdays and {t} class time slots"
        if ind.sections:
            found += f" for {len(ind.sections)} {'section' if len(ind.sections) == 1 else 'sections'}"
        return "valid", found + ".", evidence

    if cls.label and cls.strength >= 0.5 and (s.confidence < VALID_THRESHOLD or not core):
        reason = f"This looks like {cls.label}"
        if cls.terms:
            reason += f" (it mentions {', '.join(repr(x) for x in cls.terms[:3])})"
        reason += ", not a class timetable."
        return ("invalid" if s.confidence < INVALID_THRESHOLD or cls.strength >= 0.75 and not core else "uncertain"), \
            reason, evidence

    if s.confidence < INVALID_THRESHOLD:
        if w == 0 and t == 0:
            reason = "No weekdays or class times were found in this file."
        elif w == 0:
            reason = "No weekdays were found, so this cannot be a weekly class timetable."
        elif t == 0:
            reason = "No class time slots were found."
        else:
            reason = "The file does not contain a timetable table with weekdays and class times."
        return "invalid", reason, evidence

    missing = []
    if w < 3:
        missing.append("fewer than three weekdays")
    if t < 2:
        missing.append("fewer than two class time slots")
    if not structure:
        missing.append("no table with weekdays and class times as headings")
    if not academic:
        missing.append("almost no subjects or course codes")
    if not ind.university_terms and not ind.timetable_terms:
        missing.append("no university or timetable heading")
    reason = ("Some timetable details were found, but it could not be confirmed as an official class timetable"
              + (f" ({'; '.join(missing[:3])})" if missing else "") + ".")
    return "uncertain", reason, evidence
