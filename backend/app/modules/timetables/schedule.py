"""Time helpers over a user's lecture records (Phase 08): the class in progress / next class, with real dates."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _at(base: datetime, day_offset: int, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return (base + timedelta(days=day_offset)).replace(hour=h, minute=m, second=0, microsecond=0)


def local_now(now_utc: datetime, tz: str) -> datetime:
    return now_utc.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo(tz))


def next_class(lectures: list[dict], now_utc: datetime, tz: str) -> Optional[dict]:
    """The class in progress, otherwise the next one (searching up to 7 days ahead, wrapping to next week).
    Returns the lecture dict plus `starts_at` / `ends_at` (UTC, naive) and `in_progress`."""
    if not lectures:
        return None
    now = local_now(now_utc, tz)
    best = None
    for offset in range(0, 8):
        day = DAYS[(now.weekday() + offset) % 7]
        for lec in sorted((x for x in lectures if x.get("day") == day), key=lambda x: x["start"]):
            start, end = _at(now, offset, lec["start"]), _at(now, offset, lec["end"])
            if end <= now:
                continue
            best = (lec, start, end)
            break
        if best:
            break
    if best is None:
        return None
    lec, start, end = best
    utc = ZoneInfo("UTC")
    return {**lec, "starts_at": start.astimezone(utc).replace(tzinfo=None),
            "ends_at": end.astimezone(utc).replace(tzinfo=None), "in_progress": start <= now < end}
