"""Result types of personal timetable matching (Phase 06)."""
from __future__ import annotations

from typing import Literal, Optional

from ai_engine.models import EngineModel

MatchStatus = Literal["matched", "needs_confirmation", "not_found"]


class MatchCandidate(EngineModel):
    key: str  # section id (students) or faculty identity key (faculty)
    label: str  # what the user sees
    detail: str = ""
    score: Optional[float] = None  # faculty: 0..100 name similarity
    department: Optional[str] = None
    spellings: list[str] = []  # faculty: how the name is printed in the timetable
    lectures: int = 0
    sections: list[str] = []
    source_pages: list[int] = []


class MatchResult(EngineModel):
    kind: Literal["student", "faculty"]
    status: MatchStatus
    message: str
    query: str  # what was matched (profile summary)
    selected: Optional[str] = None  # set when status == matched
    method: Optional[str] = None  # faculty: alias | exact | exact+department
    candidates: list[MatchCandidate] = []
    evidence: list[str] = []
    warnings: list[str] = []

    def allows(self, key: str) -> bool:
        """A personal timetable may only be built for the matched key or one of the offered candidates."""
        return self.status != "not_found" and any(c.key == key for c in self.candidates)
