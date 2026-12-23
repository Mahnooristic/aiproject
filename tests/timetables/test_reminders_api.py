"""Phase 09: the reminder plan the phone schedules, reminder preferences and per-user isolation.

Pure parts with fixed inputs; API parts against the REAL MongoDB (replica set) with the real V-4 timetable.
Section BCS-FA25-3B has the "Database Systems-Lab" on Monday 10:00-13:00 (two slots): ONE reminder at 09:30."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from ai_engine.matching import student_sessions
from app.modules.reminders.service import reminder_key
from app.modules.timetables.activation import reminder_sessions
from app.modules.timetables.models import SessionRecord
from database import C

from ..auth.conftest import bearer
from . import versions_docs as vd
from .test_versions_api import V4, activate, student

KHI = ZoneInfo("Asia/Karachi")


def _session(id_, day, start, end, subject, kind="laboratory"):
    return SessionRecord(id=id_, day=day, start=start, end=end, subject=subject, class_type=kind, slot_indices=[0],
                         sections=["BCS-FA25-3B"], source_pages=[1], confidence=1.0)


# ------------------------------------------------------------------ pure

def test_two_slot_lab_gets_one_reminder_even_from_raw_cells():
    raw = [_session("a", "Monday", "10:00", "11:30", "Database Systems-Lab"),
           _session("b", "Monday", "11:30", "13:00", "Database Systems-Lab"),  # second slot of the same lab
           _session("c", "Monday", "13:30", "15:00", "Software Engineering", "lecture"),
           _session("d", "Monday", "15:00", "16:30", "Software Engineering", "lecture"),  # a separate lecture
           _session("e", "Tuesday", "11:30", "13:00", "Database Systems-Lab")]  # another day: its own lab
    assert [s.id for s in reminder_sessions(raw)] == ["a", "c", "d", "e"]


def test_consolidated_v4_lab_is_one_session_and_key_is_stable():
    week = student_sessions(vd.v4(), "BCS-FA25-3B")
    labs = [s for s in week if s.day == "Monday" and "Database" in s.subject]
    assert len(labs) == 1 and (labs[0].start, labs[0].end, labs[0].consolidated) == ("10:00", "13:00", True)
    assert reminder_sessions(week) == sorted(week, key=lambda s: (["Monday", "Tuesday", "Wednesday", "Thursday",
                                                                    "Friday"].index(s.day), s.start))
    d = {"class_day": "Monday", "class_start": "10:00", "class_end": "13:00", "subject": "Database Systems-Lab",
         "room": "CS LAB-2", "class_type": "laboratory", "lead_minutes": 30, "timezone": "Asia/Karachi"}
    assert reminder_key(d) == reminder_key(dict(d)) and reminder_key(d) != reminder_key(d | {"room": "CS LAB-1"})
    assert reminder_key(d) != reminder_key(d | {"lead_minutes": 15})


# ------------------------------------------------------------------ API

api_test = pytest.mark.mongodb


async def plan(api, t):
    r = await api.get("/reminders/plan", headers=bearer(t))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def local(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KHI)


@api_test
async def test_plan_one_reminder_per_class_30_minutes_before(api, db):
    t = await student(api, batch="FA25", section="B")
    await activate(api, t, "v4.pdf", V4())
    p = await plan(api, t)
    lectures = [d async for d in db[C.LECTURES].find({"user_id": t["user"]["id"]})]
    assert p["enabled"] and p["lead_minutes"] == 30 and p["user_id"] == t["user"]["id"]
    assert len(p["reminders"]) == len(lectures) == 14  # one per consolidated class
    assert len({r["key"] for r in p["reminders"]}) == 14  # no duplicates
    lab = [r for r in p["reminders"] if r["subject"] == "Database Systems-Lab"]
    assert len(lab) == 1  # the two-slot lab: ONE reminder
    lab = lab[0]
    assert (lab["class_start"], lab["class_end"], lab["remind_day"], lab["remind_at"], lab["room"]) == (
        "10:00", "13:00", "Monday", "09:30", "CS LAB-2")
    assert not any(r["remind_at"] == "11:00" and r["remind_day"] == "Monday" for r in p["reminders"])
    fire = local(lab["next_fire_at"])  # timezone: 09:30 in Karachi, whatever the server's zone
    assert (fire.strftime("%A"), fire.strftime("%H:%M")) == ("Monday", "09:30")
    now = datetime.now(timezone.utc)
    for r in p["reminders"]:
        f = datetime.fromisoformat(r["next_fire_at"].replace("Z", "+00:00"))
        assert now < f <= now.replace(microsecond=0) + __import__("datetime").timedelta(days=7)  # never in the past
        s = datetime.strptime(r["class_start"], "%H:%M")
        a = datetime.strptime(r["remind_at"], "%H:%M")
        assert (s - a).seconds == 30 * 60


@api_test
async def test_replacement_updates_only_that_users_reminders(api, db):
    a = await student(api)  # BCS-FA26-1A
    b = await student(api, batch="FA25", section="B")
    await activate(api, a, "v3.xlsx", vd.v3_bytes())
    await activate(api, b, "v4.pdf", V4())
    b_before = sorted([d async for d in db[C.REMINDERS].find({"user_id": b["user"]["id"]})], key=lambda d: d["_id"])
    keys_v3 = {r["key"]: r for r in (await plan(api, a))["reminders"]}
    await activate(api, a, "v4.pdf", V4())  # A replaces V3 with V4
    keys_v4 = {r["key"]: r for r in (await plan(api, a))["reminders"]}
    # B's reminder records are exactly as they were: nothing cancelled, nothing added
    b_after = sorted([d async for d in db[C.REMINDERS].find({"user_id": b["user"]["id"]})], key=lambda d: d["_id"])
    assert b_after == b_before and all(d["status"] == "scheduled" for d in b_after)
    # A: the old records are cancelled, the new plan is the V4 classes; unchanged classes keep their key
    a_id = a["user"]["id"]
    assert await db[C.REMINDERS].count_documents({"user_id": a_id, "status": "scheduled"}) == len(keys_v4)
    assert await db[C.REMINDERS].count_documents({"user_id": a_id, "status": "cancelled",
                                                  "cancelled_reason": "timetable_replaced"}) == len(keys_v3)
    assert set(keys_v3) != set(keys_v4)  # V3 -> V4 changed some classes
    for k in set(keys_v3) & set(keys_v4):
        assert keys_v3[k]["class_start"] == keys_v4[k]["class_start"]


@api_test
async def test_preferences_lead_time_and_switch_off_are_per_user(api, db):
    a = await student(api, batch="FA25", section="B")
    b = await student(api, batch="FA25", section="B")
    await activate(api, a, "v4.pdf", V4())
    await activate(api, b, "v4.pdf", V4())
    r = await api.get("/reminders/preferences", headers=bearer(a))
    assert r.json()["data"] | {"updated_at": None} == {"enabled": True, "lead_minutes": 30,
                                                       "lead_choices": [5, 10, 15, 20, 30, 45, 60], "updated_at": None}
    b_before = [d async for d in db[C.REMINDERS].find({"user_id": b["user"]["id"]})]
    r = await api.put("/reminders/preferences", headers=bearer(a), json={"lead_minutes": 15})
    assert r.status_code == 200 and r.json()["data"]["lead_minutes"] == 15
    lab = next(x for x in (await plan(api, a))["reminders"] if x["subject"] == "Database Systems-Lab")
    assert (lab["remind_at"], lab["lead_minutes"]) == ("09:45", 15)
    assert await db[C.REMINDERS].count_documents({"user_id": a["user"]["id"], "status": "cancelled",
                                                  "cancelled_reason": "lead_time_changed"}) == 14
    assert [d async for d in db[C.REMINDERS].find({"user_id": b["user"]["id"]})] == b_before  # untouched
    assert all(x["lead_minutes"] == 30 for x in (await plan(api, b))["reminders"])
    # a lead time chosen before any timetable (no transaction needed) is used by the later activation
    c = await student(api)
    assert (await api.put("/reminders/preferences", headers=bearer(c), json={"lead_minutes": 10})).status_code == 200
    await activate(api, c, "v3.xlsx", vd.v3_bytes())
    assert {x["lead_minutes"] for x in (await plan(api, c))["reminders"]} == {10}
    # off: the plan is empty (the phone cancels its alarms) but the records are kept
    r = await api.put("/reminders/preferences", headers=bearer(a), json={"enabled": False})
    p = await plan(api, a)
    assert r.json()["data"]["enabled"] is False and p["enabled"] is False and p["reminders"] == []
    assert await db[C.REMINDERS].count_documents({"user_id": a["user"]["id"], "status": "scheduled"}) > 0
    assert len((await plan(api, b))["reminders"]) == 14
    bad = await api.put("/reminders/preferences", headers=bearer(a), json={"lead_minutes": 7})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_lead"


@api_test
async def test_plan_is_private_and_needs_sign_in(api):
    a = await student(api, batch="FA25", section="B")
    await activate(api, a, "v4.pdf", V4())
    other = await student(api)
    p = await plan(api, other)
    assert p["reminders"] == [] and p["timetable_id"] is None and p["user_id"] == other["user"]["id"]
    assert (await api.get("/reminders/plan")).status_code == 401
    assert (await api.put("/reminders/preferences", json={"enabled": False})).status_code == 401
    listed = (await api.get("/reminders", headers=bearer(a))).json()["data"]
    fires = [x["next_fire_at"] for x in listed]
    assert len(listed) == 14 and fires == sorted(fires)  # computed now, soonest first
