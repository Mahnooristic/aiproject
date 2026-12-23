"""Constructed timetable documents for version tests, derived from the REAL V-4 extraction.

Only the V-4 PDF exists, so the other versions are built from it and exported as XLSX with the semester and
version printed in the title row (as a university's Excel export would carry them):
* `v3`: "Fall-2026 (V-3)", BCS-FA26-1A with known differences from V-4 (one room changed, one class moved to
  another slot, one class that V-4 adds is missing);
* `spring`: "Spring 2027 (V-1)", the same class one semester later (heading BCS-FA26-2A);
* `unlabelled`: no semester or version printed.
The differences are known in advance, so tests can check the reported differences exactly.
"""
from __future__ import annotations

import functools

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from ai_engine.extraction import extract_file
from ai_engine.extraction.export import to_xlsx

FULL = DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"
UNI = "COMSATS University Islamabad, Vehari Campus Centralized Timetable"


@functools.lru_cache(maxsize=1)
def v4():
    return extract_file(FULL.read_bytes(), FULL.name, "application/pdf")


def section(section_id: str = "BCS-FA26-1A"):
    return next(s for s in v4().sections if s.section_id == section_id)


@functools.lru_cache(maxsize=None)
def v3_changes(section_id: str = "BCS-FA26-1A") -> dict:
    """What V-3 looks like compared with V-4 for this section (the 'truth' for difference tests)."""
    sec = section(section_id)
    lectures = [x for x in sec.lectures if x.class_type.value != "laboratory" and len(x.slot_indices) == 1]
    room_changed, moved, missing = lectures[0], lectures[1], lectures[2]
    taken = {(x.day, i) for x in sec.lectures for i in x.slot_indices}
    slots = {s.index: s for s in v4().slots if not s.is_break}
    free = next((d, i) for d in sec.days for i in slots if (d, i) not in taken and i != moved.slot_indices[0])
    return {"room_changed": room_changed, "old_room": "CS-99", "moved": moved, "moved_to": free,
            "missing_in_v3": missing}


def v3_bytes(section_id: str = "BCS-FA26-1A") -> bytes:
    sec = section(section_id)
    ch = v3_changes(section_id)
    slots = {s.index: s for s in v4().slots if not s.is_break}
    out = []
    for x in sec.lectures:
        if x.id == ch["missing_in_v3"].id:
            continue
        if x.id == ch["room_changed"].id:
            x = x.model_copy(update={"room": ch["old_room"]})
        if x.id == ch["moved"].id:
            day, idx = ch["moved_to"]
            x = x.model_copy(update={"day": day, "slot_indices": [idx], "start": slots[idx].start,
                                     "end": slots[idx].end})
        out.append(x)
    return to_xlsx(sec.model_copy(update={"lectures": out}), v4().slots, f"{UNI} Fall-2026 (V-3)")


def spring_bytes(section_id: str = "BCS-FA26-1A") -> bytes:
    sec = section(section_id)
    nxt = section_id.replace("-1", "-2", 1)
    return to_xlsx(sec.model_copy(update={"section_id": nxt, "heading_raw": nxt}), v4().slots,
                   f"{UNI} Spring-2027 (V-1)")


def unlabelled_bytes(section_id: str = "BCS-FA26-1A") -> bytes:
    sec = section(section_id)
    lectures = [x.model_copy(update={"room": "ROOM-X"}) if i == 0 else x for i, x in enumerate(sec.lectures)]
    return to_xlsx(sec.model_copy(update={"lectures": lectures}), v4().slots, UNI)
