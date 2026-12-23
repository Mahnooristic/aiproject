"""Departments: the codes printed in the timetable, the names users register with, and the programmes they own.

Only mappings that are certain are listed. Anything unknown is "not checked": department is used as
supporting evidence (and to tell apart teachers with the same name), never as the only reason for a match.
"""
from __future__ import annotations

import re
from typing import Optional

# timetable code -> canonical department
CODE_TO_DEPARTMENT = {
    "CS": "computer science", "SE": "computer science",
    "MS": "management sciences",
    "ES": "environmental sciences",
    "HUM": "humanities",
    "BTY": "biotechnology",
    "MTH": "mathematics", "MATH": "mathematics",
    "PHY": "physics", "CHEM": "chemistry", "EE": "electrical engineering", "ENG": "humanities",
}

# words a user may type -> canonical department
_ALIASES = {
    "computer science": ["computer science", "computer sciences", "cs", "software engineering", "se",
                         "computing", "information technology", "it"],
    "management sciences": ["management sciences", "management science", "ms", "business administration",
                            "management", "accounting and finance", "commerce"],
    "environmental sciences": ["environmental sciences", "environmental science", "es", "agriculture",
                               "environment"],
    "humanities": ["humanities", "hum", "english", "islamic studies", "social sciences"],
    "biotechnology": ["biotechnology", "bty", "biosciences", "bio technology"],
    "mathematics": ["mathematics", "math", "maths", "mth"],
    "physics": ["physics", "phy"],
    "chemistry": ["chemistry", "chem"],
    "electrical engineering": ["electrical engineering", "ee", "electrical and computer engineering"],
}
_LOOKUP = {alias: canon for canon, aliases in _ALIASES.items() for alias in aliases}

# programme code -> department that runs it (only programmes certain from the COMSATS Vehari timetable)
PROGRAM_DEPARTMENT = {
    "BCS": "computer science", "BSE": "computer science",
    "BBA": "management sciences", "BAF": "management sciences",
    "BEN": "humanities",
    "BTY": "biotechnology",
    "BES": "environmental sciences",
}


def canonical_department(text: Optional[str]) -> Optional[str]:
    """'Department of Computer Science' / 'CS' / 'cs' -> 'computer science'; None when unknown."""
    if not text:
        return None
    t = re.sub(r"[^a-z& ]", " ", text.lower()).replace("&", " and ")
    t = re.sub(r"\b(department|dept|of|the|faculty)\b", " ", t)
    t = " ".join(t.split())
    if t.upper() in CODE_TO_DEPARTMENT:
        return CODE_TO_DEPARTMENT[t.upper()]
    return _LOOKUP.get(t)


def departments_agree(a: Optional[str], b: Optional[str]) -> Optional[bool]:
    """True / False when both are known, None when either cannot be interpreted (not checked)."""
    ca, cb = canonical_department(a), canonical_department(b)
    if ca is None or cb is None:
        return None
    return ca == cb
