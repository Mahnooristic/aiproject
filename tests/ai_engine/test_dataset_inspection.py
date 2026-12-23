"""Inspection of the real COMSATS Vehari Fall-2026 timetable PDF (80 pages)."""
from pathlib import Path

import pytest
from pydantic import ValidationError

from ai_engine.inspection.dataset import inspect_pdf
from ai_engine.models import ClassType, ExtractedSession, TimeSlot

DATASET = Path(__file__).resolve().parents[2] / "ai_engine" / "datasets" / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"


@pytest.fixture(scope="module")
def report():
    return inspect_pdf(DATASET)


def test_document_identity(report):
    assert report.page_count == 80
    assert (report.semester, report.version_label, report.document_date) == ("Fall-2026", "V-4", "2026-10-05")
    assert (report.institution, report.campus) == ("COMSATS University Islamabad", "Vehari")
    assert report.sha256 == "363aa1024ea3564e8d4dec612678605033a79a048b05f7019fc273285750fc09"


def test_structure(report):
    assert report.text_layer_pages == 80 and report.scanned_pages == 0
    assert report.pages_with_grid == 80
    assert len(report.sections) == 80 and len(set(report.sections)) == 80
    assert {"BCS-FA26-1A", "BCS-FA26-1B", "BCS-FA26-1C", "BCS-SP26-2", "BCS-SP25-4A", "BCS-SP25-4B"} <= set(report.sections)
    assert report.pages[6].section == "BCS-SP25-4A"  # page 7
    assert report.programs["BCS"] == 20 and sum(report.programs.values()) == 80
    assert report.time_slot_header[0] == "8:30 - 10:00 AM" and len(report.time_slot_header) == 7
    assert all(set(p.weekdays_found) >= {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"} for p in report.pages)


def test_base_models_validate():
    TimeSlot(index=1, label="1 8:30-10:00", start="08:30", end="10:00")
    with pytest.raises(ValidationError):
        TimeSlot(index=1, label="x", start="8:30", end="10:00")
    s = ExtractedSession(section="BCS-SP25-4A", day="Thursday", start="10:00", end="13:00", slot_indices=[2, 3],
                         subject="Artificial Inteligence -Lab", class_type=ClassType.LAB, source_page=7, confidence=0.97)
    assert s.class_type is ClassType.LAB
    with pytest.raises(ValidationError):
        ExtractedSession(section="x", day="Monday", start="08:30", end="10:00", subject="s",
                         class_type="lecture", source_page=0, confidence=1.0)
