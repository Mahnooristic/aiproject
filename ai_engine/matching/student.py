"""Student matching: the authenticated student's profile -> the section(s) of an extracted timetable.

Keys: programme + batch (both required; batch alone never matches) + section letter, checked against the
registration number (which encodes batch and programme, e.g. SP25-BCS-001) and the department.

Outcomes:
* matched             exactly one section is supported by the timetable structure;
* needs_confirmation  the profile fits more than one section, or fits only with a caveat (no section letter
                      printed, group labels, registration number disagreeing): the user must choose;
* not_found           nothing in this timetable fits; the message says what the timetable does list.
"""
from __future__ import annotations

import re
from typing import Optional

from ai_engine.extraction.models import ExtractionResult, SectionTimetable

from .departments import PROGRAM_DEPARTMENT, canonical_department
from .models import MatchCandidate, MatchResult

_REG = re.compile(r"^(FA|SP)(\d{2})-([A-Z]{2,6})-(\d{1,4})$")


def _candidate(s: SectionTimetable, reason: str) -> MatchCandidate:
    return MatchCandidate(key=s.section_id, label=s.section_id, detail=reason, lectures=len(s.lectures),
                          sections=[s.section_id], source_pages=[s.source_page])


def _label(program: str, batch: str, letter: Optional[str]) -> str:
    return f"{program} {batch}" + (f" section {letter}" if letter else "")


def match_student(result: ExtractionResult, *, registration_number: str, program: str, batch: str,
                  section: Optional[str], department: Optional[str]) -> MatchResult:
    program, batch = program.strip().upper(), batch.strip().upper()
    letter = (section or "").strip().upper() or None
    evidence: list[str] = []
    warnings: list[str] = []

    m = _REG.match((registration_number or "").strip().upper())
    reg_conflict = False
    if m:
        reg_batch, reg_program = m.group(1) + m.group(2), m.group(3)
        if (reg_batch, reg_program) != (batch, program):
            reg_conflict = True
            warnings.append(f"Your registration number {registration_number} is for {reg_program} {reg_batch}, "
                            f"but your profile says {program} {batch}.")
        else:
            evidence.append(f"registration number {registration_number} confirms {program} {batch}")
    expected = PROGRAM_DEPARTMENT.get(program)
    given = canonical_department(department)
    if expected and given and expected != given:
        warnings.append(f"{program} is run by {expected.title()}, but your profile department is {department}.")
    elif expected and given:
        evidence.append(f"department {department} runs {program}")

    same_batch = [s for s in result.sections if (s.program or "").upper() == program and (s.batch or "").upper() == batch]
    unnamed = [s for s in result.sections if not s.program]
    if not same_batch and unnamed:
        # The timetable names its classes in its own way ("BSCS 3rd Semester Section B"): nothing here proves which
        # one is the student's, so they choose. Classes whose section letter fits come first.
        tail = re.compile(rf"(?:\bsec(?:tion)?\s*[:\-]?\s*|\d\s?-?\s?){re.escape(letter)}$", re.I) if letter else None
        unnamed.sort(key=lambda s: not (tail and tail.search(s.section_id)))
        return MatchResult(kind="student", status="needs_confirmation", query=_label(program, batch, letter),
                           message="This timetable does not print COMSATS section names. Choose your class.",
                           candidates=[_candidate(s, f"page {s.source_page}") for s in unnamed],
                           evidence=evidence, warnings=warnings)
    if not same_batch:
        others = sorted({s.batch for s in result.sections if (s.program or "").upper() == program and s.batch})
        msg = (f"This timetable has no classes for {program} {batch}."
               + (f" It lists {program} for batches {', '.join(others)}." if others else
                  f" It does not list the programme {program} at all."))
        return MatchResult(kind="student", status="not_found", message=msg + " Check the programme and batch "
                           "in your profile, or share the timetable that includes your class.",
                           query=_label(program, batch, letter), evidence=evidence, warnings=warnings)

    lettered = [s for s in same_batch if s.section_letter]
    if letter:
        exact = [s for s in same_batch if (s.section_letter or "").upper() == letter]
        groups = [s for s in same_batch if s.group_label and s.group_label.upper().replace(" ", "") ==
                  letter.replace(" ", "")]
        exact = exact or groups
        if len(exact) == 1 and not reg_conflict:
            s = exact[0]
            return MatchResult(kind="student", status="matched", query=_label(program, batch, letter),
                               message=f"Your class is {s.section_id}.", selected=s.section_id,
                               candidates=[_candidate(s, f"{program} {batch}, section {letter}")],
                               evidence=evidence + [f"the timetable prints the section {s.section_id}"],
                               warnings=warnings)
        if exact:
            return MatchResult(kind="student", status="needs_confirmation", query=_label(program, batch, letter),
                               message="Please confirm your class.", warnings=warnings, evidence=evidence,
                               candidates=[_candidate(s, f"{program} {batch}, section {letter}") for s in exact])
        if not lettered:
            # the batch is printed without section letters: one section, or group labels
            return MatchResult(
                kind="student", status="needs_confirmation", query=_label(program, batch, letter),
                message=(f"This timetable does not print a section {letter} for {program} {batch}; it lists "
                         + ", ".join(s.section_id for s in same_batch) + ". Is one of these your class?"),
                candidates=[_candidate(s, "printed without a section letter") for s in same_batch],
                evidence=evidence, warnings=warnings)
        listed = ", ".join(s.section_id for s in same_batch)
        return MatchResult(kind="student", status="not_found", query=_label(program, batch, letter),
                           message=(f"This timetable has no section {letter} for {program} {batch}. It lists "
                                    f"{listed}. If your section changed, update it in your profile."),
                           evidence=evidence, warnings=warnings)

    # no section letter in the profile
    if len(same_batch) == 1 and not lettered and not same_batch[0].group_label and not reg_conflict:
        s = same_batch[0]
        return MatchResult(kind="student", status="matched", query=_label(program, batch, None),
                           message=f"Your class is {s.section_id}.", selected=s.section_id,
                           candidates=[_candidate(s, f"the only section of {program} {batch}")],
                           evidence=evidence + [f"the timetable lists one section for {program} {batch}"],
                           warnings=warnings)
    return MatchResult(
        kind="student", status="needs_confirmation", query=_label(program, batch, None),
        message=(f"{program} {batch} has {len(same_batch)} sections in this timetable. Choose yours (you can "
                 "also add your section to your profile)." if len(same_batch) > 1 else
                 "Please confirm your class."),
        candidates=[_candidate(s, f"section {s.section_letter or s.group_label or '-'}") for s in same_batch],
        evidence=evidence, warnings=warnings)
