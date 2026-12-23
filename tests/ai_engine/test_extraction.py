"""Phase 05: timetable extraction engine, measured against the real COMSATS Vehari Fall-2026 V-4 timetable.

References: a hand transcription of 7 pages (gold/comsats_v4_pages.json) and an independent pdfplumber extractor
(reference_pdfplumber.py) for all 80 pages. OCR paths are compared with the digital result of the same page.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import time
from pathlib import Path

import pymupdf
import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from ai_engine.extraction import (ExtractionPipeline, ExtractionRefused, ExtractionResult, MODULES, extract_file)
from ai_engine.extraction.export import to_csv, to_xlsx
from ai_engine.extraction.normalize import parse_faculty, parse_section, split_annotations
from ai_engine.extraction.sources import render_pdf_page
from ai_engine.extraction.understanding import Fields, ocr_fix_fields
from ai_engine.models import ClassType, MergeEvidence

from .reference_pdfplumber import extract as reference_extract

SOURCE = DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"
GOLD = json.loads((Path(__file__).parent / "gold" / "comsats_v4_pages.json").read_text())
needs_ocr = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract OCR is not installed")


from ai_engine.extraction.evaluate import norm  # case / whitespace only ("BTY- Lab" == "BTY-Lab")


def fac(lec):
    return lec.faculty.raw if lec.faculty else None


def row(lec):
    return lec.day, lec.start, lec.end, lec.subject_raw, lec.room, fac(lec), lec.class_type


@pytest.fixture(scope="module")
def digital() -> ExtractionResult:
    return extract_file(SOURCE.read_bytes(), SOURCE.name, "application/pdf")


@pytest.fixture(scope="module")
def by_page(digital):
    return {s.source_page: s for s in digital.sections}


# ------------------------------------------------------------------ digital PDF, whole document

def test_all_80_pages_extracted_without_ocr(digital):
    st = digital.stats
    assert (st.pages, st.sections, st.pages_ocr) == (80, 80, 0)
    assert st.lectures == 856
    assert digital.validation.passed and digital.validation.errors == 0
    assert len({s.section_id for s in digital.sections}) == 80  # BAG-FA23-7 Agro / Soil S are distinct
    assert all(not s.section_id.startswith("Page") for s in digital.sections)
    assert [s.source_page for s in digital.sections] == list(range(1, 81))
    doc = digital.document
    assert (doc.semester, doc.version_label, doc.version_number, doc.page_count) == ("Fall 2026", "V-4", 4, 80)
    assert doc.document_date == "2026-10-05"
    assert "pymupdf-text" in digital.methods and not any("ocr" in m or "tesseract" in m for m in digital.methods)


def test_matches_hand_transcription_field_by_field(by_page):
    total = 0
    for page in GOLD["pages"]:
        sec = by_page[page["page"]]
        assert sec.section_id == page["section_id"]
        assert sec.enrollment == page["enrollment"]
        assert sec.home_rooms == page["home_rooms"]
        got = [(x.day, x.start, x.end, norm(x.subject_raw), norm(x.room), norm(fac(x)), x.class_type.value, x.annotations)
               for x in sec.lectures]
        want = [(d, a, b, norm(s), norm(r), norm(f), t, ann) for d, a, b, s, r, f, t, ann in page["lectures"]]
        assert got == want, page["page"]
        total += len(want)
    assert total == 75


def test_matches_independent_pdfplumber_extraction_on_every_page(by_page):
    ref = reference_extract(SOURCE)
    assert len(ref) == 80
    same = total = 0
    for p, recs in ref.items():
        ours = {(x.day, x.start, x.end, norm(x.subject_raw), norm(x.room), norm(fac(x))) for x in by_page[p].lectures}
        theirs = {(d, a, b, norm(s), norm(r), norm(f)) for d, a, b, s, r, f in recs}
        assert ours == theirs, (p, ours ^ theirs)
        same += len(ours & theirs)
        total += len(theirs)
    assert same == total == 856


def test_lab_over_two_slots_is_one_record(digital):
    labs = [x for s in digital.sections for x in s.lectures if x.class_type == ClassType.LAB]
    multi = [x for x in labs if len(x.slot_indices) == 2]
    assert len(multi) == 152 == digital.stats.labs_consolidated
    assert sum(1 for x in multi if x.merge_evidence == MergeEvidence.MERGED_CELL) == 132
    assert sum(1 for x in multi if x.merge_evidence == MergeEvidence.IDENTICAL_ADJACENT) == 20
    for x in multi:
        a, b = x.slot_indices
        assert b == a + 1 and x.start < x.end
        assert not (a == 3 and b == 4)  # never across the break
    # no section has two records that together form one lab
    for s in digital.sections:
        for p, q in zip(s.lectures, s.lectures[1:]):
            if p.day == q.day and p.end == q.start and p.class_type == ClassType.LAB:
                assert (p.subject_raw, p.room, fac(p)) != (q.subject_raw, q.room, fac(q))


def test_specific_lab_from_document(by_page):
    # page 1, Friday: "Programming Fundamentals-Lab" printed as one merged cell over slots 4 and 5
    lab = next(x for x in by_page[1].lectures if x.day == "Friday" and x.subject_raw == "Programming Fundamentals-Lab")
    assert (lab.start, lab.end, lab.room, fac(lab)) == ("13:30", "16:30", "CS LAB-2", "Dr.Rab Nawaz(CS)")
    assert lab.slot_indices == [4, 5] and lab.merge_evidence == MergeEvidence.MERGED_CELL
    assert not [x for x in by_page[1].lectures if x.day == "Friday" and x.start == "15:00"]


def test_identical_adjacent_non_labs_stay_separate_with_warning(digital):
    fq = [x for s in digital.sections for x in s.lectures if "same lecture also in the previous slot" in x.warnings]
    assert {x.source_page for x in fq} == {44, 46, 67, 68, 70}
    assert all(x.subject == "Fahm-e-Quran-I" and x.class_type != ClassType.LAB for x in fq)
    assert all(len(x.slot_indices) == 1 for x in fq)


def test_class_types_and_annotations(digital):
    lecs = [x for s in digital.sections for x in s.lectures]
    for x in lecs:
        assert (x.class_type == ClassType.LAB) == bool(re.search(r"(?i)lab\b", x.subject_raw)), x.subject_raw
        if x.class_type == ClassType.EXTENDED:
            assert "2Hrs" in x.annotations
            assert "2-hour class; the printed slot time is used" in " ".join(x.warnings)
    assert sum(x.class_type == ClassType.LAB for x in lecs) == 178
    assert split_annotations("Applied Physics(2Hrs)") == ("Applied Physics", ["2Hrs"])
    assert split_annotations("Introduction to Entrepreneurship(2H)") == ("Introduction to Entrepreneurship", ["2Hrs"])
    assert split_annotations("Information Security(2 CR)") == ("Information Security", ["2Cr"])
    assert split_annotations("Islamic Studies -2Cr")[1] == ["2Cr"]


def test_slots_break_and_free_periods(digital, by_page):
    teaching = [(s.index, s.start, s.end) for s in digital.slots if not s.is_break]
    assert teaching == [(1, "08:30", "10:00"), (2, "10:00", "11:30"), (3, "11:30", "13:00"),
                        (4, "13:30", "15:00"), (5, "15:00", "16:30"), (6, "16:30", "18:00")]
    assert [(s.start, s.end) for s in digital.slots if s.is_break] == [("13:00", "13:30")]
    sec = by_page[1]
    taken = sum(len(x.slot_indices) for x in sec.lectures)
    assert len(sec.free_periods) == 5 * 6 - taken
    assert sec.days == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def test_faculty_and_sections_parsed(digital):
    f = parse_faculty("Dr.Rab Nawaz(CS)")
    assert (f.name, f.department) == ("Dr. Rab Nawaz", "CS")
    assert parse_section("BCS-FA26-1A(50)")["enrollment"] == 50
    agro = parse_section("BAG-FA23-7 Agro")
    assert agro["section_id"] == "BAG-FA23-7 Agro" and agro["group_label"] == "Agro"
    names = {t.name for t in digital.faculty}
    assert len(digital.faculty) == 150 and "Dr. Rab Nawaz" in names
    rab = next(t for t in digital.faculty if t.name == "Dr. Rab Nawaz")
    assert rab.lectures == sum(1 for s in digital.sections for x in s.lectures if x.faculty and x.faculty.name == rab.name)


def test_every_record_carries_provenance_and_confidence(digital):
    for s in digital.sections:
        assert s.source_page and 0 <= s.confidence <= 1
        for x in s.lectures:
            assert x.source_page == s.source_page and x.source_cells
            assert 0 < x.confidence <= 1 and x.section_id == s.section_id and x.id


def test_json_schema_round_trip(digital):
    data = json.loads(digital.model_dump_json())
    for key in ("engine_version", "document", "slots", "days", "sections", "faculty", "rooms", "stats", "validation"):
        assert key in data
    lec = data["sections"][0]["lectures"][0]
    for key in ("day", "start", "end", "subject", "faculty", "room", "class_type", "source_page", "confidence"):
        assert key in lec
    assert ExtractionResult.model_validate(data) == digital


def test_progress_reports_all_14_modules():
    pipe = ExtractionPipeline((DATASETS / "positive/comsats_bcs_fa26_1a_page.pdf").read_bytes(), "p.pdf", None)
    steps = list(pipe.steps())
    assert [s.key for s in steps] == [k for k, _ in MODULES] and len(steps) == 14
    status = {s.key: s.status for s in steps}
    assert status["pdf"] == "passed" and status["excel"] == "skipped" and status["ocr"] == "skipped"
    assert pipe.result.sections[0].section_id == "BCS-FA26-1A"


def test_full_document_is_fast(digital):
    t = time.perf_counter()
    extract_file(SOURCE.read_bytes(), SOURCE.name, "application/pdf")
    assert time.perf_counter() - t < 10


# ------------------------------------------------------------------ refusal, missing values

@pytest.mark.parametrize("name", ["negative/invoice_stationery.pdf", "negative/sales_report.xlsx",
                                  "negative/contacts.csv", "negative/book_introduction_to_algorithms.pdf",
                                  "ambiguous/exam_datesheet_fall2026.pdf"])
def test_documents_that_are_not_valid_timetables_are_refused(name):
    with pytest.raises(ExtractionRefused) as e:
        extract_file((DATASETS / name).read_bytes(), name, None)
    assert e.value.report.decision != "valid"


def test_missing_values_are_none_not_invented():
    r = extract_file((DATASETS / "positive/timetable_24h_abbreviations.csv").read_bytes(), "t.csv", None)
    lecs = [x for s in r.sections for x in s.lectures]
    assert lecs and all(x.room is None and x.faculty is None for x in lecs)
    assert all("no room" in " ".join(x.warnings) for x in lecs)


# ------------------------------------------------------------------ spreadsheets

@pytest.mark.parametrize("name", ["positive/personal_timetable_bcs_fa26_1a.xlsx",
                                  "positive/personal_timetable_bcs_fa26_1a.csv",
                                  "positive/timetable_days_as_columns.xls"])
def test_personal_spreadsheets(name):
    r = extract_file((DATASETS / name).read_bytes(), name, None)
    lecs = r.sections[0].lectures
    assert len(lecs) == 13
    lab = [x for x in lecs if x.class_type == ClassType.LAB and len(x.slot_indices) == 2]
    assert len(lab) == 1  # the lab printed in two cells is one record
    pf = next(x for x in lecs if x.subject == "Pre Calculus I (Medical)")
    assert (pf.room, pf.faculty.name) == ("SE-1", "Dr. Muhammad Amjad")


def test_xlsx_and_csv_round_trip_of_every_section(digital):
    title = " ".join(x for x in (digital.document.institution, digital.document.campus, digital.document.title) if x)
    for sec in digital.sections:
        for fn, ext in ((to_xlsx, "xlsx"), (to_csv, "csv")):
            back = extract_file(fn(sec, digital.slots, title), f"t.{ext}", None).sections[0]
            assert [row(x) for x in back.lectures] == [row(x) for x in sec.lectures], (sec.section_id, ext)
            assert back.section_id == sec.section_id


# ------------------------------------------------------------------ OCR: scans and photos

def test_ocr_corrections_are_narrow():
    f = ocr_fix_fields(Fields("Fahm-e-Quran-ll", "cSs-5", "Dr.Zain UI Abidin (Hum"))
    assert (f.subject, f.room, f.faculty) == ("Fahm-e-Quran-II", "CS-5", "Dr.Zain Ul Abidin (Hum)")
    f = ocr_fix_fields(Fields("Programming", "Fundamentals-Lab CS LAB-2", "lram Gul(HUM)"))
    assert (f.subject, f.room, f.faculty) == ("Programming Fundamentals-Lab", "CS LAB-2", "Iram Gul(HUM)")
    assert ocr_fix_fields(Fields("Calculus", "CS-12", "Dr. Ali (CS)")) == Fields("Calculus", "CS-12", "Dr. Ali (CS)")


def _accuracy(ref, got):
    cand = {(x.day, x.start): x for x in got}
    found = [cand.get((x.day, x.start)) for x in ref]
    ok = lambda f: sum(1 for r, c in zip(ref, found) if c is not None and norm(f(r)) == norm(f(c))) / len(ref)  # noqa
    return sum(c is not None for c in found) / len(ref), ok(lambda x: f"{x.start}-{x.end}"), ok(lambda x: x.subject_raw)


@needs_ocr
def test_scanned_pdf_uses_ocr_and_matches_digital(by_page):
    src = pymupdf.open(SOURCE)
    scan = pymupdf.open()
    for i in (0, 51):
        pg = scan.new_page(width=src[i].rect.width, height=src[i].rect.height)
        pg.insert_image(pg.rect, pixmap=src[i].get_pixmap(dpi=200))
    r = extract_file(scan.tobytes(), "scan.pdf", "application/pdf")
    assert r.stats.pages_ocr == 2
    assert [s.section_id for s in r.sections] == [by_page[1].section_id, by_page[52].section_id]
    for sec, p in zip(r.sections, (1, 52)):
        found, times, subjects = _accuracy(by_page[p].lectures, sec.lectures)
        assert found == 1.0 and times == 1.0 and subjects >= 0.8, (p, found, times, subjects)
        assert all(x.confidence < 1.0 for x in sec.lectures)  # OCR is never reported as certain


@needs_ocr
@pytest.mark.parametrize("name,page", [("positive/comsats_page_sideways_photo.jpg", 41),
                                       ("positive/comsats_page_phone_photo.jpg", 7)])
def test_photos(name, page, by_page):
    r = extract_file((DATASETS / name).read_bytes(), name, None)
    sec = r.sections[0]
    assert sec.section_id == by_page[page].section_id
    found, times, subjects = _accuracy(by_page[page].lectures, sec.lectures)
    assert found == 1.0 and times == 1.0 and subjects >= 0.8, (found, times, subjects)


@needs_ocr
def test_image_lab_is_one_record(by_page):
    img = render_pdf_page(pymupdf.open(SOURCE), 0, dpi=200)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    sec = extract_file(buf.getvalue(), "p1.png", "image/png").sections[0]
    lab = [x for x in sec.lectures if x.day == "Friday" and x.class_type == ClassType.LAB]
    assert len(lab) == 1 and (lab[0].start, lab[0].end) == ("13:30", "16:30")
