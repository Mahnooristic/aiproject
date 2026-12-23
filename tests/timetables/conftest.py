"""Timetable tests reuse the Phase 02 fixtures: the full API on a fresh database of the REAL MongoDB."""
from ..auth import conftest as _auth

api = _auth.api
db = _auth.db
