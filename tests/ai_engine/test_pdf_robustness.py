"""PDFs as people really share them: bytes after the end marker, scans with an app footer, outlined text, other time
formats, afternoon slots without PM, and days printed across the top."""
from __future__ import annotations

import shutil

import pymupdf
import pytest

from ai_engine.classification import classify_file
from ai_engine.classification.filecheck import extension_of
from ai_engine.classification.indicators import TIME_RANGE, parse_time_range
from ai_engine.datasets.build_datasets import ROOT as DATASETS
from ai_engine.extraction import extract_file
from ai_engine.extraction.normalize import class_label
from ai_engine.matching import match_student, student_sessions

PAGE = (DATASETS / "positive/comsats_bcs_fa26_1a_page.pdf").read_bytes()
FULL = (DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf").read_bytes()
needs_ocr = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract OCR is not installed")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
SUBJECTS = ["Programming Fundamentals", "Applied Calculus", "Functional English", "Applied Physics", "ICT Lab"]
EXPECTED = [("08:30", "10:00"), ("10:00", "11:30"), ("11:30", "13:00"), ("13:30", "15:00")]


def rows(data: bytes) -> list[tuple]:
    r = extract_file(data, "timetable.pdf", "application/pdf")
    assert r.validation.passed
    return sorted((x.day, x.start, x.end, x.subject, x.room, x.faculty and x.faculty.name)
                  for s in r.sections for x in s.lectures)


def timetable(slots: list[str], *, days_on_top: bool = False, grid: bool = True) -> bytes:
    doc = pymupdf.open()
    p = doc.new_page(width=842, height=595)
    p.insert_text((40, 30), "COMSATS University Islamabad Class Timetable Fall 2026", fontsize=12)
    p.insert_text((40, 60), "BCS-FA26-1A", fontsize=20)
    down, across = (slots, DAYS) if days_on_top else (DAYS, slots)
    x0, y0, w, h = 40, 80, 760 / (len(across) + 1), 470 / (len(down) + 1)
    if grid:
        for i in range(len(down) + 2):
            p.draw_line((x0, y0 + i * h), (x0 + w * (len(across) + 1), y0 + i * h))
        for j in range(len(across) + 2):
            p.draw_line((x0 + j * w, y0), (x0 + j * w, y0 + h * (len(down) + 1)))

    def put(i: int, j: int, text: str, size: float = 8) -> None:
        for k, line in enumerate(text.split("\n")):
            p.insert_text((x0 + j * w + 4, y0 + i * h + 14 + k * 13), line, fontsize=size)

    for j, t in enumerate(across):
        put(0, j + 1, t)
    for i, t in enumerate(down):
        put(i + 1, 0, t)
    for d in range(len(DAYS)):
        for s in range(len(slots)):
            if (d + s) % 3 != 2:
                put(*((s + 1, d + 1) if days_on_top else (d + 1, s + 1)),
                    f"{SUBJECTS[(d + s) % 5]}\nCS-{s + 1}\nDr. Ali Khan(CS)", 7)
    return doc.tobytes()


def expected_rows() -> list[tuple]:
    return sorted((DAYS[d], *EXPECTED[s], SUBJECTS[(d + s) % 5], f"CS-{s + 1}", "Dr. Ali Khan")
                  for d in range(5) for s in range(4) if (d + s) % 3 != 2)


# ------------------------------------------------------------------ "damaged" files that are not damaged

@pytest.mark.parametrize("data", [
    PAGE + b"\n" + bytes(4096), PAGE + b"\n<!-- " + b"x" * 5000 + b" -->", PAGE[:PAGE.rfind(b"%%EOF")],
    PAGE[:PAGE.rfind(b"startxref") - 200], b"\r\nheader\r\n" * 20 + PAGE,
], ids=["zero padding", "text appended", "no end marker", "no cross-reference", "bytes in front"])
def test_repairable_pdf_reads_exactly_like_the_original(data):
    assert rows(data) == rows(PAGE)


@pytest.mark.parametrize("data", [FULL[:200_000], FULL[:590_000], PAGE[:200_000], PAGE[:300_000],
                                  b"%PDF-1.7\n" + bytes(5000)])
def test_half_downloaded_pdf_is_still_refused(data):
    r = classify_file(data, "t.pdf", "application/pdf")
    assert r.decision == "invalid" and "damaged" in r.reason


@pytest.mark.parametrize("name,ext", [("Timetable V-4. Fall 2026", ""), ("BCS timetable v1.2", ""), ("a.b.PDF", "pdf"),
                                      ("setup.exe", "exe"), ("notes.txt", "txt"), ("song.mp3", "mp3"), ("x.7z", "7z")])
def test_a_dot_in_a_title_is_not_an_extension(name, ext):
    assert extension_of(name) == ext


# ------------------------------------------------------------------ text layer that is not the page

def scan(footer: str = "") -> bytes:
    src, out = pymupdf.open(stream=PAGE, filetype="pdf"), pymupdf.open()
    page = out.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, stream=src[0].get_pixmap(dpi=200).tobytes("jpeg"))
    if footer:
        page.insert_text((20, page.rect.height - 8), footer, fontsize=6)
    return out.tobytes()


def outlined() -> bytes:
    """Letters drawn as shapes ("convert to curves"), plus the unreadable text layer of a font without a map."""
    page = pymupdf.open(stream=timetable(["8:30-10:00", "10:00-11:30", "11:30-1:00", "1:30-3:00"]), filetype="pdf")[0]
    svg = pymupdf.open(stream=page.get_svg_image(text_as_path=True).encode(), filetype="svg")
    out = pymupdf.open(stream=svg.convert_to_pdf(), filetype="pdf")
    out[0].insert_text((20, 20), "\x01\x02 \x03" * 30, fontsize=4, render_mode=3)
    assert not out[0].get_images()
    return out.tobytes()


@needs_ocr
def test_scan_with_a_scanner_app_footer_is_read_with_ocr():
    r = extract_file(scan("Scanned with CamScanner - https://www.camscanner.com/ page 1"), "scan.pdf", "application/pdf")
    assert r.stats.pages_ocr == 1 and r.sections[0].section_id == "BCS-FA26-1A" and r.stats.lectures == 12


@needs_ocr
def test_text_drawn_as_outlines_is_read_with_ocr():
    r = extract_file(outlined(), "t.pdf", "application/pdf")
    assert r.stats.pages_ocr == 1
    assert [(x.day, x.start) for x in r.sections[0].lectures if x.day == "Monday"] == \
        [("Monday", "08:30"), ("Monday", "10:00"), ("Monday", "13:30")]


# ------------------------------------------------------------------ headers and orientation

HEADERS = {
    "afternoon without PM": ["8:30-10:00", "10:00-11:30", "11:30-1:00", "1:30-3:00"],
    "AM/PM once per slot": ["8:30 - 10:00 AM", "10:00 - 11:30 AM", "11:30 AM - 1:00 PM", "1:30 - 3:00 PM"],
    "dots": ["8.30-10.00", "10.00-11.30", "11.30-1.00", "1.30-3.00"],
    "four digits": ["0830-1000", "1000-1130", "1130-1300", "1330-1500"],
    "wrapped with a dash": ["8:30 -\n10:00", "10:00 -\n11:30", "11:30 -\n1:00", "1:30 -\n3:00"],
    "wrapped with to": ["8:30 AM\nto\n10:00 AM", "10:00 AM\nto\n11:30 AM", "11:30 AM\nto\n1:00 PM", "1:30 PM\nto\n3:00 PM"],
    "stacked": ["8:30\n10:00", "10:00\n11:30", "11:30\n1:00", "1:30\n3:00"],
}


@pytest.mark.parametrize("days_on_top", [False, True], ids=["days down", "days across"])
@pytest.mark.parametrize("header", list(HEADERS))
def test_every_header_style_gives_every_class(header, days_on_top):
    assert rows(timetable(HEADERS[header], days_on_top=days_on_top)) == expected_rows()


@pytest.mark.parametrize("days_on_top", [False, True], ids=["days down", "days across"])
def test_without_ruling_lines(days_on_top):
    assert rows(timetable(HEADERS["afternoon without PM"], days_on_top=days_on_top, grid=False)) == expected_rows()


@pytest.mark.parametrize("days_on_top", [False, True], ids=["days down", "days across"])
def test_start_times_only(days_on_top):
    got = extract_file(timetable(["8:30", "10:00", "11:30", "1:30"], days_on_top=days_on_top), "t.pdf", "application/pdf")
    assert [(s.start, s.end) for s in got.slots] == [("08:30", "10:00"), ("10:00", "11:30"), ("11:30", "13:30"),
                                                     ("13:30", "15:00")]
    assert got.stats.lectures == len(expected_rows())
    assert any("start times only" in w for w in got.sections[0].warnings)  # the assumption is stated


@pytest.mark.parametrize("text,expected", [
    ("1:30-3:00", (810, 900)), ("12:30-1:30", (750, 810)), ("11:00 - 12:30 PM", (660, 750)),
    ("11:00 AM - 12:00", (660, 720)), ("8:30 \u2212 10:00", (510, 600)), ("8-9 AM", (480, 540)),
    ("11-12 PM", (660, 720)), ("12-1 PM", (720, 780)), ("01:30 PM - 03:00 PM", (810, 900)),
    ("2025-2026", None), ("0300-1234567", None), ("8-9", None), ("FA26-1A", None)])
def test_time_ranges(text, expected):
    m = TIME_RANGE.search(text)
    assert (parse_time_range(m.group(1), m.group(2)) if m else None) == expected


# ------------------------------------------------------------------ class names of other universities

@pytest.mark.parametrize("text,label", [
    ("Class Schedule, Spring 2027 (Revision 2)   BS Physics 3rd Semester, Section B", "BS Physics 3rd Semester, Section B"),
    ("BSCS 3rd Semester Section B", "BSCS 3rd Semester Section B"), ("BSSE-5A", "BSSE-5A"),
    ("Class: 10-B", "Class: 10-B"), ("University of Lahore Class Timetable Fall 2026", None),
    ("Department of Basic Sciences", None)])
def test_class_label(text, label):
    assert class_label([text]) == label


def test_student_of_another_university_chooses_the_class():
    data = (DATASETS / "positive/other_university_class_schedule.pdf").read_bytes()
    r = extract_file(data, "t.pdf", "application/pdf")
    name = "BS Physics 3rd Semester, Section B"
    assert [s.section_id for s in r.sections] == [name]
    m = match_student(r, registration_number="FA25-BCS-001", program="BCS", batch="FA25", section="B", department=None)
    assert m.status == "needs_confirmation" and m.selected is None  # offered, never assumed
    assert [c.key for c in m.candidates] == [name] and len(student_sessions(r, name)) == r.stats.lectures
