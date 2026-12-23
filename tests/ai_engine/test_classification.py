"""Phase 04: document classification and validation engine, on the real COMSATS timetable and the datasets."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pymupdf
import pytest
from openpyxl import load_workbook
from PIL import Image, ImageChops, ImageStat

from ai_engine.classification import STEPS, classify_file
from ai_engine.classification import indicators as ix
from ai_engine.classification.classifier import INVALID_THRESHOLD, VALID_THRESHOLD
from ai_engine.datasets.build_datasets import ROOT as DATASETS, build

MANIFEST = json.loads((DATASETS / "manifest.json").read_text())
SOURCE = DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"
needs_ocr = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract OCR is not installed")


def classify(path: Path, mime=None, **kw):
    return classify_file(path.read_bytes(), path.name, mime, **kw)


# ------------------------------------------------------------------ datasets

@pytest.mark.parametrize("entry", MANIFEST, ids=[e["file"] for e in MANIFEST])
def test_dataset_file_gets_expected_decision(entry):
    if entry["file"].endswith((".jpg", ".png")) and shutil.which("tesseract") is None:
        pytest.skip("tesseract OCR is not installed")
    r = classify(DATASETS / entry["file"])
    assert r.decision in entry["expected"], (entry["file"], r.decision, r.confidence, r.reason)
    assert r.reason  # every decision explains itself
    assert [s.key for s in r.steps] == [k for k, _ in STEPS]
    assert r.activatable is (r.decision == "valid")
    if entry["set"] == "negative":
        assert r.confidence < INVALID_THRESHOLD or r.decision == "invalid"
    if entry["set"] != "positive":
        assert r.decision != "valid"  # nothing that is not a timetable is ever accepted


def test_dataset_has_every_required_negative_category():
    files = " ".join(e["file"] for e in MANIFEST if e["set"] == "negative")
    for needed in ("assignment", "book", "invoice", "fee_challan", "sales_report", "budget", "random_", "contacts",
                   "stock_prices", "result_card", "unrelated_news"):
        assert needed in files, needed
    assert sum(e["set"] == "ambiguous" for e in MANIFEST) >= 4


def test_committed_datasets_are_exactly_what_the_generator_builds(tmp_path):
    rebuilt = build(tmp_path)
    for e in rebuilt[1:]:
        if e["file"].endswith((".png", ".jpg")):  # the picture is what counts: encoders differ between Pillow builds
            a, b = (Image.open(d / e["file"]).convert("RGB") for d in (tmp_path, DATASETS))
            assert a.size == b.size and max(ImageStat.Stat(ImageChops.difference(a, b)).mean) < 1.0, e["file"]
            continue
        if e["file"].endswith(".xlsx"):  # likewise the cells: the XML writer depends on whether lxml is installed
            a, b = ([[[c.value for c in row] for row in ws.iter_rows()] + [sorted(map(str, ws.merged_cells.ranges))]
                     for ws in load_workbook(d / e["file"]).worksheets] for d in (tmp_path, DATASETS))
            assert a == b, e["file"]
            continue
        assert hashlib.sha256((tmp_path / e["file"]).read_bytes()).hexdigest() == \
            hashlib.sha256((DATASETS / e["file"]).read_bytes()).hexdigest(), e["file"]
    assert json.loads((tmp_path / "manifest.json").read_text()) == MANIFEST


# ------------------------------------------------------------------ the real COMSATS timetable

def test_comsats_timetable_full_report():
    r = classify(SOURCE, "application/pdf")
    assert r.decision == "valid" and r.confidence == 1.0 and r.document_type == "timetable"
    assert all(s.status == "passed" for s in r.steps), [(s.key, s.status, s.detail) for s in r.steps]
    assert (r.semester, r.version_label, r.version_number, r.version_source) == ("Fall 2026", "V-4", 4, "content")
    assert r.document_date == "2026-10-05"
    assert (r.institution, r.campus) == ("COMSATS University Islamabad", "Vehari")
    assert r.title == "COMSATS Vehari Centralized Timetable (Revised 'V-4) Fall-2026"
    assert r.page_count == 80 and r.table.kind == "day_time_matrix" and r.table.matrix_pages == 80
    assert r.table.days_on_axis == ["monday", "tuesday", "wednesday", "thursday", "friday"] and r.table.slots_on_axis == 7
    assert r.programs == ["BAF", "BAG", "BBA", "BCS", "BED", "BEN", "BES", "BMD", "BSE", "BSM", "BTY"]
    assert r.batches == ["FA23", "FA24", "FA25", "FA26", "SP23", "SP24", "SP25", "SP26"]
    # 80 pages; the two BAG-FA23-7 pages (Agro / Soil Science) share one section identifier
    assert r.section_count == 79 and "BCS-FA26-1A" in r.sections and "BAG-FA23-7" in r.sections
    assert r.indicators.weekdays == 5 and r.indicators.time_slots == 7
    assert r.ocr_used is False and r.duration_ms < 15000


def test_every_single_page_of_the_timetable_is_valid_on_its_own():
    src = pymupdf.open(SOURCE)
    decisions = []
    for i in range(src.page_count):
        d = pymupdf.open()
        d.insert_pdf(src, from_page=i, to_page=i)
        r = classify_file(d.tobytes(), f"page{i + 1}.pdf", "application/pdf")
        decisions.append((i + 1, r.decision, r.semester, r.version_label, r.section_count))
    assert all(x[1] == "valid" and x[2] == "Fall 2026" and x[3] == "V-4" and x[4] == 1 for x in decisions), \
        [x for x in decisions if x[1] != "valid"]


@needs_ocr
def test_photo_of_the_timetable_is_read_with_ocr():
    r = classify(DATASETS / "positive/comsats_page_phone_photo.jpg")
    assert r.decision == "valid" and r.ocr_used and r.table.kind == "day_time_matrix"
    assert r.semester == "Fall 2026" and "BCS-SP25-4A" in r.sections


@needs_ocr
def test_sideways_photo_is_turned_upright():
    r = classify(DATASETS / "positive/comsats_page_sideways_photo.jpg")
    assert r.decision == "valid" and r.table.kind == "day_time_matrix"


def test_without_ocr_an_image_is_uncertain_never_rejected_or_accepted():
    r = classify(DATASETS / "positive/comsats_page_screenshot.png", use_ocr=False)
    assert r.decision == "uncertain" and not r.activatable
    assert "Text recognition is not available" in r.reason


# ------------------------------------------------------------------ corrupted / empty / unsupported

def _cases():
    pdf = SOURCE.read_bytes()
    body_garbage = b"%PDF-1.7\n" + bytes(range(256)) * 400 + b"\n%%EOF\n"
    enc = pymupdf.open(SOURCE)
    buf = io.BytesIO()
    enc.save(buf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    empty_xlsx = io.BytesIO()
    from openpyxl import Workbook

    Workbook().save(empty_xlsx)
    from PIL import Image

    tiny = io.BytesIO()
    Image.new("RGB", (12, 12), "white").save(tiny, "PNG")
    return [
        ("empty file", b"", "timetable.pdf", "application/pdf", "empty", "mime"),
        ("truncated PDF", pdf[: len(pdf) // 3], "timetable.pdf", "application/pdf", "corrupt", "mime"),
        ("PDF with a damaged body", body_garbage, "timetable.pdf", "application/pdf", "corrupt", "integrity"),
        ("password-protected PDF", buf.getvalue(), "timetable.pdf", "application/pdf", "encrypted", "integrity"),
        ("Word document", docx.getvalue(), "timetable.docx", None, "unsupported", "mime"),
        ("Word renamed .xlsx", docx.getvalue(), "timetable.xlsx", None, "unsupported", "mime"),
        ("text file", b"Monday 8:30 - 10:00 Programming", "timetable.txt", "text/plain", "unsupported", "mime"),
        ("executable renamed .pdf", b"MZ" + bytes(4096), "timetable.pdf", "application/pdf", "unsupported", "mime"),
        ("1x1-ish image", tiny.getvalue(), "photo.png", "image/png", "corrupt", "integrity"),
        ("empty spreadsheet", empty_xlsx.getvalue(), "timetable.xlsx", None, "empty_spreadsheet", "decision"),
    ]


@pytest.mark.parametrize("name,data,filename,mime,doc_type,failed_step", _cases(), ids=[c[0] for c in _cases()])
def test_broken_and_unsupported_files_are_invalid_with_a_reason(name, data, filename, mime, doc_type, failed_step):
    r = classify_file(data, filename, mime)
    assert r.decision == "invalid" and not r.activatable and r.reason, (name, r.decision, r.reason)
    assert r.document_type == doc_type, (name, r.document_type)
    keys = [s.key for s in r.steps]
    failed = [s for s in r.steps if s.status == "failed"]
    assert failed and failed[0].key == failed_step, (name, [(s.key, s.status) for s in r.steps])
    after = r.steps[keys.index(failed_step) + 1:]
    if failed_step in ("mime", "integrity"):
        assert all(s.status == "skipped" for s in after)  # nothing is read from a file that failed the checks


# ------------------------------------------------------------------ decision rules

def test_thresholds_leave_a_real_uncertain_band():
    assert 0 < INVALID_THRESHOLD < VALID_THRESHOLD < 1


def test_uncertain_documents_are_never_activatable():
    for f in ("ambiguous/office_meeting_schedule.xlsx", "ambiguous/blank_timetable_template.csv",
              "ambiguous/university_bus_timetable.pdf"):
        r = classify(DATASETS / f)
        assert r.decision == "uncertain" and not r.activatable, f
        assert "could not be confirmed" in r.reason


def test_adversarial_fee_challan_with_university_semester_and_registration_number():
    r = classify(DATASETS / "negative/fee_challan_fall2026.pdf")
    assert r.decision == "invalid" and r.document_type == "fee_challan"
    assert r.reason.startswith("This looks like a fee challan")
    assert r.semester == "Fall 2026"  # metadata is still read, but it never makes a challan a timetable


# ------------------------------------------------------------------ indicator units

@pytest.mark.parametrize("a,b,expected", [
    ("8:30", "10:00 AM", (510, 600)), ("11:30 AM", "1:00 PM", (690, 780)), ("1:00", "1:30 PM", (780, 810)),
    ("08:00", "08:50", (480, 530)), ("14:00", "15:00", (840, 900)), ("11:30", "1:00", (690, 780)),
    ("4:30", "6:00 PM", (990, 1080)), ("9:00", "9:05", None), ("10:00", "23:00", None),
])
def test_time_range_parsing(a, b, expected):
    assert ix.parse_time_range(a, b) == expected


def test_weekdays_including_rotated_and_abbreviated():
    assert ix.weekday_of("Monday", False) == "monday"
    assert ix.weekday_of("yadsendeW", False) == "wednesday"  # vertical label extracted backwards
    assert ix.weekday_of("Thu", True) == "thursday"
    assert ix.weekday_of("sat", True) is None and ix.weekday_of("Sat", False) is None  # "sat" in prose


@pytest.mark.parametrize("text,ver", [("Centralized Timetable (Revised 'V-4) Fall-2026", 4), ("Version 3", 3),
                                      ("Revision 2", 2), ("RV-5", 5), ("Rev. 7", 7), ("Programming Fundamentals", None)])
def test_version(text, ver):
    assert ix.version(text) == ver


def test_semester_date_sections():
    assert ix.semester("Fall-2026") == "Fall 2026" and ix.semester("SPRING 2027 classes") == "Spring 2027"
    assert ix.document_date("COMSATS Centralized Timetable-05-Oct-2026") == "2026-10-05"
    ind = ix.detect(["BCS-FA26-1A", "BSE-SP26-2(25)", "BAG-FA23- 7 Soil S", "Reg: SP25-BCS-001", "BS Physics",
                     "BSCS 3rd semester"])
    assert {"BCS-FA26-1A", "BSE-SP26-2", "BAG-FA23-7", "BSCS-3"} <= ind.sections
    assert ind.registration_numbers == {"SP25-BCS-001"} and "SP25-BCS-001" not in ind.sections


def test_version_from_the_file_name_is_marked_as_such():
    page = pymupdf.open()
    page.insert_pdf(pymupdf.open(SOURCE), from_page=0, to_page=0)
    # remove the revision from the content: redact the heading
    p = page[0]
    for rect in p.search_for("(Revised 'V-4)"):
        p.add_redact_annot(rect)
    p.apply_redactions()
    r = classify_file(page.tobytes(), "CUI_Timetable_RV-6_Fall-2026.pdf", "application/pdf")
    assert r.decision == "valid" and r.version_number == 6 and r.version_source == "filename"
