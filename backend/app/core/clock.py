"""Single source of 'now' for security decisions (token expiry, code expiry).

Tests move time forward with `clock.advance(seconds)` instead of sleeping or faking tokens.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

_offset = timedelta(0)


def utcnow() -> datetime:
    return datetime.now(timezone.utc) + _offset


def advance(seconds: float) -> None:
    global _offset
    _offset += timedelta(seconds=seconds)


def reset() -> None:
    global _offset
    _offset = timedelta(0)


def aware(dt: datetime) -> datetime:
    """MongoDB may return naive UTC datetimes depending on client options; normalise."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
