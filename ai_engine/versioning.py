"""Timetable version detection (Phase 07): pure functions, no database.

* `content_fingerprint`: what the document says (sections and classes), independent of file bytes, filename,
  producer and extraction confidence. A re-saved / renamed file with the same timetable has the same
  fingerprint; any changed class changes it.
* `classify(incoming, current)`: how a new document relates to the user's ACTIVE timetable:
  first | duplicate | same_content | new_version | older_version | different_semester | unknown_version | invalid.
  The filename is never used to decide (only shown).
* `differences(old_sessions, new_sessions)`: class-by-class changes between two personal timetables.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

DETECTION_KINDS = ("first", "duplicate", "same_content", "new_version", "older_version", "different_semester",
                   "unknown_version", "invalid")


def _norm(s: Optional[str]) -> str:
    return " ".join((s or "").lower().split())


def content_fingerprint(sections: Iterable) -> str:
    """sha256 over the canonical content of an extraction's sections (pydantic objects or dicts)."""
    def get(o, k):
        return o.get(k) if isinstance(o, dict) else getattr(o, k)

    canon = []
    for s in sections:
        lectures = []
        for x in get(s, "lectures"):
            fac = get(x, "faculty")
            lectures.append([get(x, "day"), get(x, "start"), get(x, "end"), _norm(get(x, "subject_raw")),
                             _norm(get(x, "room")), _norm(get(fac, "raw") if fac else None),
                             str(get(x, "class_type").value if hasattr(get(x, "class_type"), "value")
                                 else get(x, "class_type"))])
        canon.append([get(s, "section_id"), sorted(lectures)])
    canon.sort(key=lambda c: c[0])
    return hashlib.sha256(json.dumps(canon, separators=(",", ":")).encode()).hexdigest()


def session_fingerprint(sessions: Iterable) -> str:
    """Fingerprint of a personal timetable's classes (dicts or objects with the session fields)."""
    def get(o, k):
        return o.get(k) if isinstance(o, dict) else getattr(o, k)
    rows = sorted([get(s, "day"), get(s, "start"), get(s, "end"), _norm(get(s, "subject")), _norm(get(s, "room")),
                   _norm(get(s, "faculty")), str(get(s, "class_type"))] for s in sessions)
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------------ semesters

_TERMS = {"spring": 1, "summer": 2, "fall": 3, "autumn": 3}
_SEM = re.compile(r"(?i)\b(spring|summer|fall|autumn)\b[\s\-]*(\d{4}|\d{2})\b")


def semester_key(semester: Optional[str]) -> Optional[tuple[int, int]]:
    """'Fall 2026' / 'FA-26' style -> (2026, 3) for ordering; None when not recognisable."""
    if not semester:
        return None
    m = _SEM.search(semester)
    if m:
        year = int(m.group(2))
        return (year + 2000 if year < 100 else year, _TERMS[m.group(1).lower()])
    m = re.search(r"(?i)\b(SP|SU|FA)[\s\-]?(\d{2})\b", semester)
    if m:
        return (2000 + int(m.group(2)), {"SP": 1, "SU": 2, "FA": 3}[m.group(1).upper()])
    return None


@dataclass
class VersionMeta:
    filename: str
    sha256: str
    content_fingerprint: Optional[str]
    validation_status: str  # upload status: extracted | validated | needs_review | invalid | failed | ...
    institution: Optional[str] = None
    semester: Optional[str] = None
    version_label: Optional[str] = None
    version_number: Optional[int] = None
    document_date: Optional[str] = None  # YYYY-MM-DD

    def label(self) -> str:
        parts = [p for p in (self.semester, self.version_label) if p]
        return " ".join(parts) if parts else "an unlabelled timetable"


@dataclass
class Detection:
    kind: str
    title: str
    lines: list[str]
    same_file: bool = False  # identical bytes
    filename_differs: bool = False
    replace_allowed: bool = True
    requires: dict[str, bool] = field(default_factory=dict)  # switch_semester / accept_older / accept_unknown


def classify(incoming: VersionMeta, current: Optional[VersionMeta]) -> Detection:
    if incoming.validation_status not in ("extracted", "validated", "processing"):
        return Detection("invalid", "Invalid Timetable File",
                         ["This file cannot be used to generate your timetable. Please share your official "
                          "university timetable."], replace_allowed=False)
    new = incoming.label()
    if current is None:
        return Detection("first", "Activate Your Timetable",
                         ["You do not have an active timetable yet.",
                          f"The document appears to be {new}.",
                          "If you continue, this becomes your personal timetable."])
    cur = current.label()
    renamed = incoming.filename != current.filename
    if incoming.sha256 == current.sha256:
        return Detection("duplicate", "Timetable Already Active",
                         [f"You already use this exact file ({cur})."]
                         + ([f"It was shared again under a different name: {incoming.filename}."] if renamed else []),
                         same_file=True, filename_differs=renamed, replace_allowed=False)
    same_label = (_norm(incoming.semester), _norm(incoming.version_label)) == (_norm(current.semester),
                                                                              _norm(current.version_label))
    if incoming.content_fingerprint and incoming.content_fingerprint == current.content_fingerprint and same_label:
        return Detection("same_content", "No Changes Found",
                         [f"This document has the same timetable as your current one ({cur}).",
                          "It is a different file" + (f" ({incoming.filename})" if renamed else "")
                          + ", but no class is different. Nothing needs to change."],
                         filename_differs=renamed, replace_allowed=False)
    ks_new, ks_cur = semester_key(incoming.semester), semester_key(current.semester)
    if ks_new and ks_cur and ks_new != ks_cur:
        later = "a later" if ks_new > ks_cur else "an earlier"
        return Detection("different_semester", "Different Semester Detected",
                         [f"Your current timetable is for {current.semester}.",
                          f"The new document is for {incoming.semester} ({later} semester).",
                          f"Do you want to switch to {incoming.semester}? Your {current.semester} timetable will "
                          "be kept in your history, not overwritten."],
                         requires={"switch_semester": True})
    if not ks_new or not ks_cur:
        return Detection("unknown_version", "Unknown Timetable Version",
                         [f"Your current timetable is {cur}.",
                          "The semester of the new document could not be determined"
                          + (" (it is not printed in the file)." if not ks_new else "."),
                          "Check that it is the right timetable before replacing yours."],
                         requires={"accept_unknown": True})
    order = _order(incoming, current)
    if order == 1:
        return Detection("new_version", "New Timetable Version Detected",
                         [f"Your current timetable is {cur}.", f"The new document appears to be {new}.",
                          "If you continue, your personal timetable will be updated."])
    if order == -1:
        return Detection("older_version", "Older Timetable Version",
                         [f"Your current timetable is {cur}.",
                          f"The new document appears to be {new}, which is older than yours.",
                          "Replacing would take you back to the older version. Keep your current timetable "
                          "unless you know the older one is correct."],
                         requires={"accept_older": True})
    reason = (f"Both documents are labelled {cur}, but their content differs." if same_label else
              "The version of the new document could not be determined.")
    return Detection("unknown_version", "Unknown Timetable Version",
                     [f"Your current timetable is {cur}.", reason,
                      "Check the differences before replacing your timetable."],
                     requires={"accept_unknown": True})


def _order(a: VersionMeta, b: VersionMeta) -> int:
    """1 when a is newer than b, -1 older, 0 unknown. Version number first, then the printed date."""
    if a.version_number is not None and b.version_number is not None and a.version_number != b.version_number:
        return 1 if a.version_number > b.version_number else -1
    if a.document_date and b.document_date and a.document_date != b.document_date:
        return 1 if a.document_date > b.document_date else -1
    return 0


# ------------------------------------------------------------------ differences

_FIELDS = ("start", "end", "day", "subject", "room", "faculty", "class_type")


def differences(old: list[dict], new: list[dict]) -> dict:
    """Changes between two personal timetables (lists of session dicts).

    Classes are paired by day + start time and the same subject; then remaining ones by subject (moved to
    another time); the rest are added / removed. Field changes are reported with old and new values."""
    def subj(s):
        return _norm(s.get("subject"))

    def brief(s):
        return {k: s.get(k) for k in ("day", "start", "end", "subject", "room", "faculty", "class_type")}

    left, right = list(old), list(new)
    changed, moved, unchanged = [], [], 0

    def pair(match):
        nonlocal unchanged
        for o in list(left):
            n = next((x for x in right if match(o, x)), None)
            if n is None:
                continue
            left.remove(o)
            right.remove(n)
            fields = {f: {"old": o.get(f), "new": n.get(f)} for f in _FIELDS if o.get(f) != n.get(f)}
            if not fields:
                unchanged += 1
            elif "day" in fields or "start" in fields:
                moved.append({"subject": n.get("subject"), "old": brief(o), "new": brief(n), "fields": fields})
            else:
                changed.append({"subject": n.get("subject"), "old": brief(o), "new": brief(n), "fields": fields})

    pair(lambda o, n: (o.get("day"), o.get("start"), subj(o)) == (n.get("day"), n.get("start"), subj(n)))
    pair(lambda o, n: (o.get("day"), o.get("start")) == (n.get("day"), n.get("start")) and
         o.get("class_type") == n.get("class_type"))
    pair(lambda o, n: subj(o) == subj(n) and o.get("class_type") == n.get("class_type"))
    return {"available": True, "added": [brief(s) for s in right], "removed": [brief(s) for s in left],
            "changed": changed, "moved": moved, "unchanged": unchanged,
            "total_changes": len(right) + len(left) + len(changed) + len(moved)}
