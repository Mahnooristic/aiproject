"""Phase 07: version detection rules (pure functions)."""
from __future__ import annotations

import pytest

from ai_engine.extraction import extract_file
from ai_engine.versioning import VersionMeta, classify, content_fingerprint, differences, semester_key

from ..timetables import versions_docs as vd


def meta(**kw):
    base = dict(filename="t.pdf", sha256="a" * 64, content_fingerprint="f1", validation_status="extracted",
                semester="Fall 2026", version_label="V-3", version_number=3)
    base.update(kw)
    return VersionMeta(**base)


@pytest.mark.parametrize("text,key", [("Fall 2026", (2026, 3)), ("Spring-2027", (2027, 1)), ("FA26", (2026, 3)),
                                      ("summer 2026", (2026, 2)), ("SP-27", (2027, 1)), (None, None), ("2026", None)])
def test_semester_key(text, key):
    assert semester_key(text) == key


def test_all_detection_kinds():
    cur = meta()
    assert classify(meta(sha256="b" * 64, content_fingerprint="f2", version_label="V-4", version_number=4),
                    cur).kind == "new_version"
    assert classify(meta(sha256="b" * 64, content_fingerprint="f2", version_label="V-2", version_number=2),
                    cur).kind == "older_version"
    d = classify(meta(filename="other name.pdf"), cur)
    assert (d.kind, d.same_file, d.filename_differs, d.replace_allowed) == ("duplicate", True, True, False)
    d = classify(meta(sha256="c" * 64, filename="resaved.pdf"), cur)
    assert (d.kind, d.replace_allowed) == ("same_content", False)
    assert classify(meta(sha256="c" * 64, content_fingerprint="f9", semester="Spring 2027", version_label="V-1",
                         version_number=1), cur).kind == "different_semester"
    assert classify(meta(sha256="c" * 64, content_fingerprint="f9", semester=None, version_label=None,
                         version_number=None), cur).kind == "unknown_version"
    d = classify(meta(sha256="c" * 64, content_fingerprint="f9"), cur)  # same label, other content
    assert d.kind == "unknown_version" and "labelled" in d.lines[1]
    assert classify(meta(validation_status="invalid"), cur).kind == "invalid"
    assert classify(meta(), None).kind == "first"


def test_order_falls_back_to_document_date_and_ignores_the_filename():
    cur = meta(version_label=None, version_number=None, document_date="2026-09-01")
    new = meta(sha256="b" * 64, content_fingerprint="f2", version_label=None, version_number=None,
               document_date="2026-10-05", filename="OLD version V-1.pdf")
    assert classify(new, cur).kind == "new_version"
    same_name = meta(sha256="b" * 64, content_fingerprint="f2", version_label="V-2", version_number=2,
                     filename="t.pdf")  # same filename as the current one: still judged by content (older)
    assert classify(same_name, meta()).kind == "older_version"
    no_number = meta(sha256="b" * 64, content_fingerprint="f2", version_label="V-2", version_number=2)
    assert classify(no_number, cur).kind == "unknown_version"  # nothing comparable: never guessed


def test_content_fingerprint_ignores_file_and_engine_details_but_not_content():
    r1 = vd.v4()
    sec = r1.sections[:3]
    shuffled = [s.model_copy(update={"confidence": 0.5, "lectures": list(reversed(s.lectures))}) for s in reversed(sec)]
    assert content_fingerprint(sec) == content_fingerprint(shuffled)
    changed = [sec[0].model_copy(update={"lectures": [sec[0].lectures[0].model_copy(update={"room": "Z-1"})]
                                         + sec[0].lectures[1:]})] + sec[1:]
    assert content_fingerprint(changed) != content_fingerprint(sec)
    assert content_fingerprint(sec) == content_fingerprint([s.model_dump(mode="json") for s in sec])


def test_differences_are_exact_for_the_constructed_v3():
    v3 = extract_file(vd.v3_bytes(), "v3.xlsx", None).sections[0]
    v4 = vd.section()
    from ai_engine.matching import student_sessions
    from ai_engine.extraction.models import ExtractionResult
    old = [s.model_dump(mode="json") for s in student_sessions(ExtractionResult(
        file_type="xlsx", document=vd.v4().document, sections=[v3], days=v4.days), "BCS-FA26-1A")]
    new = [s.model_dump(mode="json") for s in student_sessions(vd.v4(), "BCS-FA26-1A")]
    d = differences(old, new)
    ch = vd.v3_changes()
    assert [x["subject"] for x in d["added"]] == [ch["missing_in_v3"].subject]
    assert [x["subject"] for x in d["changed"]] == [ch["room_changed"].subject]
    assert [x["subject"] for x in d["moved"]] == [ch["moved"].subject]
    assert d["removed"] == [] and d["unchanged"] == 9
    assert differences(new, new)["total_changes"] == 0
