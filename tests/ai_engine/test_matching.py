"""Phase 06: student and faculty matching on the REAL COMSATS Vehari Fall-2026 V-4 timetable (80 sections,
150+ printed teacher names), plus small constructed timetables for cases the real one does not contain."""
from __future__ import annotations

import inspect
from collections import Counter

import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from ai_engine.extraction import extract_file
from ai_engine.extraction.models import ExtractionResult, Lecture, SectionTimetable
from ai_engine.extraction.normalize import parse_faculty, parse_section
from ai_engine.matching import (faculty_sessions, identities, identity_key, match_faculty, match_student,
                                student_sessions)
from ai_engine.matching.departments import canonical_department, departments_agree
from ai_engine.matching.names import normalize
from ai_engine.models import ClassType, DocumentMeta, MergeEvidence

SOURCE = DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"


@pytest.fixture(scope="module")
def tt() -> ExtractionResult:
    return extract_file(SOURCE.read_bytes(), SOURCE.name, "application/pdf")


def student(tt, program, batch, section, reg=None, department=None):
    return match_student(tt, registration_number=reg or f"{batch}-{program}-001", program=program, batch=batch,
                         section=section, department=department)


# ------------------------------------------------------------------ students

def test_every_section_is_found_from_a_matching_profile(tt):
    per_batch = Counter((s.program, s.batch) for s in tt.sections)
    for s in tt.sections:
        letter = s.section_letter or s.group_label
        m = student(tt, s.program, s.batch, letter)
        assert m.status == "matched", (s.section_id, m.message)
        assert m.selected == s.section_id and m.allows(s.section_id)
        if per_batch[(s.program, s.batch)] == 1 and not s.section_letter and not s.group_label:
            assert student(tt, s.program, s.batch, None).selected == s.section_id  # single section, no letter
    assert len(tt.sections) == 80


def test_example_bcs_sp25_section_a(tt):
    m = student(tt, "BCS", "SP25", "A", reg="SP25-BCS-001", department="Computer Science")
    assert (m.status, m.selected) == ("matched", "BCS-SP25-4A")
    assert any("registration number" in e for e in m.evidence) and any("department" in e for e in m.evidence)
    assert student(tt, "BCS", "SP25", "B").selected == "BCS-SP25-4B"


def test_different_batches_give_different_sections(tt):
    ids = {b: student(tt, "BCS", b, "A").selected for b in ("FA23", "SP24", "FA24", "SP25", "FA25", "FA26")}
    assert ids == {"FA23": "BCS-FA23-7A", "SP24": "BCS-SP24-6A", "FA24": "BCS-FA24-5A", "SP25": "BCS-SP25-4A",
                   "FA25": "BCS-FA25-3A", "FA26": "BCS-FA26-1A"}
    assert student(tt, "BSE", "FA26", "A").selected == "BSE-FA26-1A"  # same batch, other programme


def test_batch_alone_never_matches(tt):
    m = student(tt, "BCS", "SP25", None)  # programme + batch, but two sections exist
    assert m.status == "needs_confirmation" and m.selected is None
    assert {c.key for c in m.candidates} == {"BCS-SP25-4A", "BCS-SP25-4B"}
    m = student(tt, "BXY", "SP25", "A")  # the batch exists for other programmes
    assert m.status == "not_found" and not m.candidates and "BXY" in m.message


def test_no_match_messages_say_what_the_timetable_lists(tt):
    m = student(tt, "BCS", "SP25", "C")
    assert m.status == "not_found" and "BCS-SP25-4A" in m.message and "profile" in m.message
    m = student(tt, "BCS", "FA20", "A")
    assert m.status == "not_found" and "FA20" in m.message and "SP25" in m.message
    assert not m.allows("BCS-SP25-4A")  # nothing can be chosen from a not_found result


def test_group_labels_and_unlettered_batches_need_confirmation(tt):
    m = student(tt, "BAG", "FA23", None)
    assert m.status == "needs_confirmation"
    assert {c.key for c in m.candidates} == {"BAG-FA23-7 Agro", "BAG-FA23-7 Soil S"}
    assert student(tt, "BAG", "FA23", "Soil S").selected == "BAG-FA23-7 Soil S"
    m = student(tt, "BCS", "SP26", "A")  # profile says A, the timetable prints one section without a letter
    assert m.status == "needs_confirmation" and [c.key for c in m.candidates] == ["BCS-SP26-2"]


def test_registration_number_and_department_are_checked(tt):
    m = student(tt, "BCS", "SP25", "A", reg="FA25-BCS-001")
    assert m.status == "needs_confirmation" and "FA25" in m.warnings[0]
    m = student(tt, "BCS", "SP25", "A", department="Management Sciences")
    assert m.status == "matched" and "Computer Science" in m.warnings[0]


def test_student_sessions_keep_two_slot_labs_as_one(tt):
    sessions = student_sessions(tt, "BCS-FA26-1A")
    assert len(sessions) == 12
    lab = [s for s in sessions if s.day == "Friday" and s.class_type == ClassType.LAB]
    assert len(lab) == 1 and (lab[0].start, lab[0].end, lab[0].slot_indices) == ("13:30", "16:30", [4, 5])
    assert lab[0].consolidated and lab[0].room == "CS LAB-2" and lab[0].faculty == "Dr. Rab Nawaz"
    for sec in tt.sections:
        ss = student_sessions(tt, sec.section_id)
        assert len(ss) == len(sec.lectures)
        for a, b in zip(ss, ss[1:]):  # never two sessions that are really one lab
            if a.day == b.day and a.end == b.start and a.class_type == ClassType.LAB:
                assert (a.subject, a.room, a.faculty) != (b.subject, b.room, b.faculty)
    joined = [s for sec in tt.sections for s in student_sessions(tt, sec.section_id)
              if s.merge_evidence == MergeEvidence.IDENTICAL_ADJACENT]
    assert len(joined) == 20 and all(len(s.slot_indices) == 2 for s in joined)


# ------------------------------------------------------------------ faculty

def test_every_uniquely_printed_teacher_matches_from_the_printed_name(tt):
    people = identities(tt)
    norms = Counter(i.norm for i in people.values())
    checked = 0
    for i in people.values():
        dept = canonical_department(i.department)
        m = match_faculty(tt, full_name=i.display, department=dept.title() if dept else None)
        if norms[i.norm] == 1:
            assert m.status == "matched" and m.selected == i.key, (i.display, m.status, m.candidates)
            checked += 1
        else:
            assert m.status in ("matched", "needs_confirmation")
    assert checked >= 140


@pytest.mark.parametrize("name,department", [
    ("Rab Nawaz", "Computer Science"),            # title missing
    ("Dr Rab Nawaz", "Computer Science"),         # no full stop
    ("DR. RAB NAWAZ", "Computer Science"),        # case
    ("Prof. Dr. Rab Nawaz", None),                # extra title, no department
    ("rab   nawaz", "CS"),                        # spacing, department code
])
def test_titles_case_and_punctuation_are_ignored(tt, name, department):
    m = match_faculty(tt, full_name=name, department=department)
    assert (m.status, m.selected) == ("matched", identity_key("Dr. Rab Nawaz", "CS"))


@pytest.mark.parametrize("registered,printed", [
    ("Sadia Yasin", "Sadia Yaseen"),              # spelling of the same name
    ("Zain-ul-Abidin", "Dr. Zain Ul Abidin"),     # particle written joined / hyphenated
    ("Hafiz Rashad Javed", "Dr. Hafiz Rashad Javeed"),
    ("Mohammad Ashfaq", "Dr. Muhammad Ashfaq"),   # Mohammad / Muhammad
])
def test_known_spelling_variants_match(tt, registered, printed):
    m = match_faculty(tt, full_name=registered, department=None)
    assert m.status == "matched" and m.candidates[0].label.startswith(printed), (m.status, m.candidates)


@pytest.mark.parametrize("registered,printed", [
    ("Dr. Rab Nawaaz", "Dr. Rab Nawaz"),          # typo
    ("Muhammad Imran Saeed", "Dr. M. Imran Saeed"),  # initial in the timetable
    ("Iqra Andleb", "Iqra Andleeb"),
])
def test_close_variants_are_offered_never_chosen(tt, registered, printed):
    m = match_faculty(tt, full_name=registered, department=None)
    assert m.status == "needs_confirmation" and m.selected is None
    assert m.candidates[0].label.startswith(printed)


def test_same_name_two_teachers_department_decides_or_asks(tt):
    two = [i for i in identities(tt).values() if i.norm == "muhammad amjad"]
    assert {i.department for i in two} == {"ES", "MATH"}  # a real case in this timetable
    m = match_faculty(tt, full_name="Muhammad Amjad", department="Mathematics")
    assert m.status == "matched" and m.selected == identity_key("Dr. Muhammad Amjad", "MATH")
    m = match_faculty(tt, full_name="Dr. Muhammad Amjad", department="Computer Science")
    assert m.status == "needs_confirmation" and len(m.candidates) == 2
    m = match_faculty(tt, full_name="Muhammad Amjad", department=None)
    assert m.status == "needs_confirmation" and len(m.candidates) == 2


def test_partial_name_lists_all_similar_teachers(tt):
    m = match_faculty(tt, full_name="Muhammad Imran", department="Computer Science")
    assert m.status == "needs_confirmation"
    labels = [c.label for c in m.candidates]
    assert any("Imran Khan" in x for x in labels) and any("Imran Qureshi" in x for x in labels)


@pytest.mark.parametrize("name", ["John Smith", "Hina", "Ayesha", ""])
def test_no_match(tt, name):
    m = match_faculty(tt, full_name=name, department="Computer Science")
    assert m.status == "not_found" and not m.candidates and m.message


def test_confirmed_alias_wins_and_employee_id_is_not_a_key(tt):
    key = identity_key("Dr. M. Imran Saeed", "HUM")
    m = match_faculty(tt, full_name="Muhammad Imran Saeed", department=None, aliases=[key])
    assert (m.status, m.method, m.selected) == ("matched", "alias", key)
    params = set(inspect.signature(match_faculty).parameters)
    assert not any("employee" in p for p in params)


def _tt(rows: list[tuple]) -> ExtractionResult:
    """Constructed timetable: rows of (section, day, start, end, subject, room, teacher)."""
    secs: dict[str, SectionTimetable] = {}
    for n, (sid, day, a, b, subj, room, teacher) in enumerate(rows):
        info = parse_section(sid)
        sec = secs.setdefault(sid, SectionTimetable(section_id=sid, heading_raw=sid, source_page=len(secs) + 1,
                                                    confidence=1.0, days=["Monday", "Tuesday"],
                                                    **{k: v for k, v in info.items() if k != "section_id"}))
        sec.lectures.append(Lecture(id=str(n), section_id=sid, day=day, start=a, end=b, slot_indices=[n + 1],
                                    subject=subj, subject_raw=subj, faculty=parse_faculty(teacher), room=room,
                                    class_type=ClassType.LAB if "Lab" in subj else ClassType.LECTURE,
                                    source_page=sec.source_page, confidence=1.0))
    return ExtractionResult(file_type="csv", document=DocumentMeta(), sections=list(secs.values()),
                            days=["Monday", "Tuesday"])


def test_near_identical_printed_names_make_an_exact_match_ambiguous():
    t = _tt([("BCS-FA26-1A", "Monday", "08:30", "10:00", "OOP", "CS-1", "Dr. Ali Raza(CS)"),
             ("BCS-FA26-1B", "Monday", "10:00", "11:30", "DSA", "CS-2", "Dr. Ali Razza(CS)")])
    m = match_faculty(t, full_name="Ali Raza", department="Computer Science")
    assert m.status == "needs_confirmation" and len(m.candidates) == 2


def test_faculty_sessions_merge_combined_sections_and_flag_clashes():
    t = _tt([("BCS-FA26-1A", "Monday", "08:30", "10:00", "OOP", "CS-1", "Dr. Ali Raza(CS)"),
             ("BCS-FA26-1B", "Monday", "08:30", "10:00", "OOP", "CS-1", "Dr.Ali Raza(CS)"),
             ("BSE-FA26-1A", "Monday", "09:00", "10:30", "DSA", "CS-3", "Dr. Ali Raza(CS)"),
             ("BSE-FA26-1A", "Tuesday", "08:30", "11:30", "OOP-Lab", "CS LAB-1", "Ali Raza(CS)")])
    key = identity_key("Dr. Ali Raza", "CS")
    ss = faculty_sessions(t, [key])
    assert len(ss) == 3
    joint = next(s for s in ss if s.subject == "OOP")
    assert joint.sections == ["BCS-FA26-1A", "BCS-FA26-1B"] and "taught to 2 sections together" in joint.warnings
    assert all("overlaps another class in this timetable" in s.warnings for s in ss if s.day == "Monday")


def test_real_teacher_timetable(tt):
    key = identity_key("Dr. Rab Nawaz", "CS")
    ss = faculty_sessions(tt, [key])
    lectures = [x for s in tt.sections for x in s.lectures if x.faculty and identity_key(x.faculty.name,
                                                                                         x.faculty.department) == key]
    assert 0 < len(ss) <= len(lectures)
    assert sum(len(s.sections) for s in ss) == len(lectures)  # every printed class is in exactly one session
    labs = [s for s in ss if s.class_type == ClassType.LAB]
    assert labs and all(len(s.slot_indices) == 2 and s.consolidated for s in labs)


def test_names_and_departments_helpers():
    assert normalize("Dr.Zain Ul Abidin (Hum)") == normalize("Zain-ul-Abidin") == "zainul abidin"
    assert normalize("Engr. Mohammed  Ali") == "muhammad ali"
    assert canonical_department("Department of Computer Science") == "computer science"
    assert departments_agree("Mathematics", "MTH") is True and departments_agree("CS", "HUM") is False
    assert departments_agree("Underwater Basket Weaving", "CS") is None
