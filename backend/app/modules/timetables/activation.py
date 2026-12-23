"""Atomic, per-user activation of a personal timetable (Phase 07).

ONE MongoDB transaction, every write filtered by the user's id:
  1. archive the user's current active timetable (kept as version history)
  2. activate the confirmed draft
  3. replace the user's lecture records (`lectures`)
  4. update the user's dashboard (`dashboards`)
  5. cancel the user's scheduled reminders of the old timetable
  6. schedule the user's reminders of the new one (ONE reminder per consolidated class, 30 minutes - or the
     user's chosen lead time - before it starts; a two-slot lab is one class, so one reminder)
  7. record the decision in the user's version registry
If anything fails, the transaction is aborted: the old active timetable, lectures, dashboard and reminders stay
exactly as they were. Without transaction support (standalone MongoDB) activation is refused, never done
half-way.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from database import C, get_db, new_id, run_in_transaction, supports_transactions

from ...core import clock
from ...core.errors import AppError
from . import versions
from .models import UserTimetableDoc

log = logging.getLogger("smart_timetable.activation")
REMINDER_LEAD_MINUTES = 30
_DAY_INDEX = {d: i for i, d in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
                                          "Sunday"])}


def _hhmm_minus(hhmm: str, minutes: int) -> tuple[str, int]:
    """'13:30' - 30 -> ('13:00', day offset 0); '00:10' - 30 -> ('23:40', -1)."""
    h, m = map(int, hhmm.split(":"))
    total = h * 60 + m - minutes
    offset = -1 if total < 0 else 0
    total %= 24 * 60
    return f"{total // 60:02d}:{total % 60:02d}", offset


def next_fire(day: str, hhmm: str, tz: str, now: datetime) -> datetime:
    """Next weekly occurrence of `day hh:mm` in the user's time zone, as UTC."""
    zone = ZoneInfo(tz)
    local_now = now.astimezone(zone)
    h, m = map(int, hhmm.split(":"))
    days_ahead = (_DAY_INDEX[day] - local_now.weekday()) % 7
    candidate = (local_now + timedelta(days=days_ahead)).replace(hour=h, minute=m, second=0, microsecond=0)
    if candidate <= local_now:
        candidate += timedelta(days=7)
    return candidate.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def reminder_sessions(sessions: list) -> list:
    """The sessions that get a reminder: one per consolidated class. Defence in depth for labs: if two lab
    sessions of the same subject on the same day are back to back (the second starts when, or before, the first
    ends) they are one continuous lab, so only the first gets a reminder - never a second one for the second slot."""
    keep: list = []
    lab_run: dict[tuple[str, str], str] = {}  # (day, subject) -> end of the lab run kept so far
    for s in sorted(sessions, key=lambda x: (_DAY_INDEX.get(x.day, 9), x.start)):
        if s.class_type == "laboratory":
            k = (s.day, s.subject.strip().lower())
            if k in lab_run and s.start <= lab_run[k]:
                lab_run[k] = max(lab_run[k], s.end)
                continue
            lab_run[k] = s.end
        keep.append(s)
    return keep


def reminder_docs(user_id: str, t: UserTimetableDoc, tz: str, now: datetime,
                  lead: int = REMINDER_LEAD_MINUTES) -> list[dict]:
    out = []
    for s in reminder_sessions(t.sessions):
        at, offset = _hhmm_minus(s.start, lead)
        day = list(_DAY_INDEX)[(_DAY_INDEX[s.day] + offset) % 7]
        out.append({"_id": new_id(), "user_id": user_id, "timetable_id": t.id, "session_id": s.id,
                    "class_day": s.day, "class_start": s.start, "class_end": s.end, "day": day, "remind_at": at,
                    "lead_minutes": lead, "timezone": tz, "subject": s.subject, "room": s.room,
                    "class_type": s.class_type, "status": "scheduled", "next_fire_at": next_fire(day, at, tz, now),
                    "created_at": now, "updated_at": now})
    return out


def lecture_docs(user_id: str, t: UserTimetableDoc, now: datetime) -> list[dict]:
    return [{"_id": new_id(), "user_id": user_id, "timetable_id": t.id, "session_id": s.id, "day": s.day,
             "start": s.start, "end": s.end, "slot_indices": s.slot_indices, "subject": s.subject, "room": s.room,
             "faculty": s.faculty, "class_type": s.class_type, "sections": s.sections, "consolidated": s.consolidated,
             "semester": t.semester, "version_label": t.version_label, "created_at": now} for s in t.sessions]


def dashboard_doc(user_id: str, t: UserTimetableDoc, reminders: int, now: datetime) -> dict:
    return {"user_id": user_id, "active_timetable_id": t.id, "semester": t.semester,
            "version_label": t.version_label, "university": t.institution, "labels": t.match.labels,
            "session_count": len(t.sessions), "lab_count": sum(s.class_type == "laboratory" for s in t.sessions),
            "reminders_scheduled": reminders, "activated_at": now, "updated_at": now}


# test hook: a fault injected between the steps proves the rollback (never set outside tests)
_FAULT_AFTER_STEP: Optional[int] = None


def _fault(step: int) -> None:
    if _FAULT_AFTER_STEP == step:
        raise RuntimeError(f"injected failure after step {step}")


async def activate(user_id: str, draft: UserTimetableDoc, *, reason: str, tz: str) -> Optional[str]:
    """Runs the 7 steps for THIS user. Returns the id of the archived previous timetable (or None)."""
    if not await supports_transactions():
        raise AppError("Timetables can only be activated on a database that supports transactions "
                       "(MongoDB Atlas or a replica set). Nothing was changed.", code="transactions_unavailable",
                       status_code=503)
    db = get_db()
    now = clock.utcnow()

    async def steps(session) -> Optional[str]:
        old = await versions.active_of(user_id, session=session)
        if old is not None:  # 1. archive
            res = await db[C.USER_TIMETABLES].update_one(
                {"_id": old.id, "user_id": user_id, "status": "active"},
                {"$set": {"status": "archived", "archived_at": now, "archived_reason": reason,
                          "replaced_by": draft.id, "updated_at": now}}, session=session)
            if res.matched_count != 1:
                raise AppError("Your timetable changed meanwhile. Reload and try again.", code="conflict",
                               status_code=409)
        _fault(1)
        res = await db[C.USER_TIMETABLES].update_one(  # 2. activate
            {"_id": draft.id, "user_id": user_id, "status": "draft"},
            {"$set": {"status": "active", "confirmed_at": now, "replaces": old.id if old else None,
                      "updated_at": now}}, session=session)
        if res.matched_count != 1:
            raise AppError("This timetable changed meanwhile. Reload it.", code="conflict", status_code=409)
        _fault(2)
        await db[C.LECTURES].delete_many({"user_id": user_id}, session=session)  # 3. lecture records
        lectures = lecture_docs(user_id, draft, now)
        if lectures:
            await db[C.LECTURES].insert_many(lectures, session=session)
        _fault(3)
        prefs = await db[C.REMINDER_PREFERENCES].find_one({"_id": user_id, "user_id": user_id}, session=session)
        reminders = reminder_docs(user_id, draft, tz, now, (prefs or {}).get("lead_minutes", REMINDER_LEAD_MINUTES))
        await db[C.DASHBOARDS].update_one(  # 4. dashboard
            {"_id": user_id}, {"$set": dashboard_doc(user_id, draft, len(reminders), now), "$inc": {"revision": 1}},
            upsert=True, session=session)
        _fault(4)
        await db[C.REMINDERS].update_many(  # 5. cancel this user's old reminders
            {"user_id": user_id, "status": "scheduled"},
            {"$set": {"status": "cancelled", "cancelled_at": now, "cancelled_reason": "timetable_replaced",
                      "updated_at": now}}, session=session)
        _fault(5)
        if reminders:  # 6. schedule the new ones
            await db[C.REMINDERS].insert_many(reminders, session=session)
        _fault(6)
        await versions.note_decision(user_id, draft.upload_id, "activated", draft.id, session=session)  # 7.
        if old is not None:
            await versions.note_decision(user_id, old.upload_id, "archived", old.id, session=session)
        _fault(7)
        return old.id if old else None

    archived = await run_in_transaction(steps)
    log.info("user %s activated timetable %s (%s)%s", user_id, draft.id, reason,
             f", archived {archived}" if archived else "")
    return archived
