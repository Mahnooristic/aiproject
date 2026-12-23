"""Class reminders for the phone (Phase 09).

The server keeps ONE reminder record per consolidated class of the user's active timetable (written by the
atomic activation, Phase 07). The phone turns them into local Android alarms: it fetches the *plan*
(`GET /reminders/plan`), schedules what is new, cancels what is gone and keeps what is unchanged. Each plan
item has a stable `key` built from what the reminder says (day, times, subject, room, lead time), so an
unchanged class keeps its alarm across a timetable replacement and a changed one is replaced.

Everything here is scoped to ONE user id; no function reads or writes another user's records.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from database import C, get_db, run_in_transaction, supports_transactions

from ...core.errors import AppError
from ..timetables import activation, versions

LEAD_CHOICES = (5, 10, 15, 20, 30, 45, 60)
DEFAULT_LEAD = activation.REMINDER_LEAD_MINUTES  # 30


def reminder_key(d: dict) -> str:
    """Stable identity of a reminder on the phone: same class, same time, same text -> same key."""
    raw = "|".join(str(d.get(k) or "") for k in ("class_day", "class_start", "class_end", "subject", "room",
                                                  "class_type", "lead_minutes", "timezone"))
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def with_next_fire(docs: list[dict], now: datetime) -> list[dict]:
    """Scheduled records get `next_fire_at` computed for `now` (the stored value is only the first one);
    sorted soonest first."""
    out = []
    for d in docs:
        if d.get("status") == "scheduled":
            d = d | {"next_fire_at": activation.next_fire(d["day"], d["remind_at"], d["timezone"], now)}
        out.append(d)
    return sorted(out, key=lambda d: d["next_fire_at"])


async def upcoming(user_id: str, now: datetime, limit: int = 5) -> list[dict]:
    docs = [d async for d in get_db()[C.REMINDERS].find({"user_id": user_id, "status": "scheduled"})]
    return with_next_fire(docs, now)[:limit]


async def get_preferences(user_id: str) -> dict:
    doc = await get_db()[C.REMINDER_PREFERENCES].find_one({"_id": user_id, "user_id": user_id})
    return {"enabled": doc["enabled"], "lead_minutes": doc["lead_minutes"], "updated_at": doc["updated_at"]} \
        if doc else {"enabled": True, "lead_minutes": DEFAULT_LEAD, "updated_at": None}


async def update_preferences(user_id: str, *, enabled: Optional[bool], lead_minutes: Optional[int], tz: str,
                             now: datetime) -> dict:
    """Saves the user's settings. A new lead time re-writes THIS user's scheduled reminder records (cancel the
    old ones, write new ones) in one transaction; no other user's record is touched."""
    current = await get_preferences(user_id)
    new = {"enabled": current["enabled"] if enabled is None else enabled,
           "lead_minutes": current["lead_minutes"] if lead_minutes is None else lead_minutes}
    if new["lead_minutes"] not in LEAD_CHOICES:
        raise AppError(f"lead_minutes must be one of {', '.join(map(str, LEAD_CHOICES))}", code="invalid_lead",
                       status_code=422)
    db = get_db()
    doc = {"user_id": user_id, **new, "updated_at": now}
    if new["lead_minutes"] == current["lead_minutes"]:
        await db[C.REMINDER_PREFERENCES].update_one({"_id": user_id}, {"$set": doc}, upsert=True)
        return doc
    if await versions.active_of(user_id) is not None and not await supports_transactions():
        raise AppError("Changing the reminder time needs a database that supports transactions. Nothing was "
                       "changed.", code="transactions_unavailable", status_code=503)

    async def steps(session: Any) -> None:
        await db[C.REMINDER_PREFERENCES].update_one({"_id": user_id}, {"$set": doc}, upsert=True, session=session)
        active = await versions.active_of(user_id, session=session)
        if active is None:
            return
        await db[C.REMINDERS].update_many(
            {"user_id": user_id, "status": "scheduled"},
            {"$set": {"status": "cancelled", "cancelled_at": now, "cancelled_reason": "lead_time_changed",
                      "updated_at": now}}, session=session)
        fresh = activation.reminder_docs(user_id, active, tz, now, new["lead_minutes"])
        if fresh:
            await db[C.REMINDERS].insert_many(fresh, session=session)
        await db[C.DASHBOARDS].update_one({"_id": user_id, "user_id": user_id},
                                          {"$set": {"reminders_scheduled": len(fresh), "updated_at": now}},
                                          session=session)

    if await supports_transactions():
        await run_in_transaction(steps)
    else:  # no active timetable (checked above): only the preference document is written
        await steps(None)
    return doc


async def plan(user_id: str, now: datetime) -> dict:
    """What the phone should have scheduled for this user right now."""
    db = get_db()
    prefs = await get_preferences(user_id)
    state = await db[C.DASHBOARDS].find_one({"_id": user_id, "user_id": user_id}) or {}
    docs = [d async for d in db[C.REMINDERS].find({"user_id": user_id, "status": "scheduled"})]
    items = []
    for d in with_next_fire(docs, now):
        items.append({"key": reminder_key(d), "reminder_id": d["_id"], "session_id": d["session_id"],
                      "timetable_id": d["timetable_id"], "subject": d["subject"], "room": d.get("room"),
                      "class_type": d["class_type"], "class_day": d["class_day"], "class_start": d["class_start"],
                      "class_end": d.get("class_end") or d["class_start"], "remind_day": d["day"],
                      "remind_at": d["remind_at"], "lead_minutes": d["lead_minutes"], "timezone": d["timezone"],
                      "next_fire_at": d["next_fire_at"].replace(tzinfo=timezone.utc)})
    return {"user_id": user_id, "enabled": prefs["enabled"], "lead_minutes": prefs["lead_minutes"],
            "timetable_id": state.get("active_timetable_id"), "version_label": state.get("version_label"),
            "semester": state.get("semester"), "revision": state.get("revision", 0), "generated_at": now,
            "reminders": items if prefs["enabled"] else []}
