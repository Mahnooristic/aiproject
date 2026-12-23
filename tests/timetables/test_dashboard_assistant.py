"""Phase 08: dashboard next class, notifications feed and the timetable assistant.

Pure parts are tested with fixed times; the API parts against the REAL MongoDB with the real V-4 timetable."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ai_engine.matching import student_sessions
from app.modules.assistant.engine import answer
from app.modules.timetables.schedule import local_now, next_class

from ..auth.conftest import bearer
from . import versions_docs as vd
from .test_versions_api import V4, activate, share, student, teacher


def lectures(section="BCS-FA26-1A"):
    out = []
    for s in student_sessions(vd.v4(), section):
        d = s.model_dump(mode="json")
        d["session_id"] = d.pop("id")
        d["faculty"] = s.faculty
        out.append(d)
    return out


def utc(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


# ------------------------------------------------------------------ next class (pure)

def test_next_class_today_in_progress_and_wraparound():
    week = lectures()
    friday_lab = next(x for x in week if x["day"] == "Friday" and x["class_type"] == "laboratory")
    # 2026-12-11 is a Friday; 12:00 Karachi = 07:00 UTC
    nc = next_class(week, utc(2026, 12, 11, 7, 0), "Asia/Karachi")
    first_after_noon = min((x for x in week if x["day"] == "Friday" and x["start"] >= "12:00"), key=lambda x: x["start"])
    assert nc["session_id"] == first_after_noon["session_id"] and not nc["in_progress"]
    # 14:00 Karachi on Friday: inside the 13:30–16:30 lab, which is ONE class
    nc = next_class(week, utc(2026, 12, 11, 9, 0), "Asia/Karachi")
    assert nc["session_id"] == friday_lab["session_id"] and nc["in_progress"]
    assert nc["starts_at"] == datetime(2026, 12, 11, 8, 30) and nc["ends_at"] == datetime(2026, 12, 11, 11, 30)
    # Saturday evening: wraps to Monday's first class
    nc = next_class(week, utc(2026, 12, 12, 15, 0), "Asia/Karachi")
    monday_first = min((x for x in week if x["day"] == "Monday"), key=lambda x: x["start"])
    assert nc["session_id"] == monday_first["session_id"] and nc["starts_at"].date().isoformat() == "2026-12-14"
    assert next_class([], utc(2026, 12, 11, 7, 0), "Asia/Karachi") is None


# ------------------------------------------------------------------ assistant (pure, grounded)

NOW = local_now(utc(2026, 12, 9, 4, 0), "Asia/Karachi")  # Wednesday 09:00 in Karachi


@pytest.mark.parametrize("question,intent", [
    ("What is my next class?", "next_class"), ("what do I have tomorrow", "day"), ("Monday classes", "day"),
    ("When am I free on Wednesday?", "free_time"), ("When are my labs?", "labs"), ("how many classes", "count"),
    ("hello", "help"), ("tell me a joke about cats", "unknown")])
def test_assistant_intents(question, intent):
    week = lectures()
    a = answer(question, week, NOW, next_class(week, utc(2026, 12, 9, 4, 0), "Asia/Karachi"))
    assert a.intent == intent, (question, a.intent, a.text)


def test_assistant_answers_only_from_the_timetable():
    week = lectures()
    lab = next(x for x in week if x["day"] == "Friday" and x["class_type"] == "laboratory")
    a = answer("Who teaches Programming Fundamentals?", week, NOW)
    assert a.intent == "teacher_of" and "Dr. Rab Nawaz" in a.text
    a = answer("where is programming fundamentals lab", week, NOW)
    assert a.intent == "room_of" and "CS LAB-2" in a.text
    a = answer("When are my labs?", week, NOW)
    assert lab["session_id"] in [s["session_id"] for s in a.sessions]
    assert "Friday 13:30–16:30" in a.text  # the two-slot lab is one class
    a = answer("Am I free at 2pm on Friday?", week, NOW)
    assert a.intent == "at_time" and a.text.startswith("No") and "13:30–16:30" in a.text
    a = answer("Am I free at 8:00 on Saturday?", week, NOW)
    assert a.text.startswith("Yes")
    # every class mentioned in any answer exists in the timetable
    known = {x["session_id"] for x in week}
    for q in ("next class", "tomorrow", "labs", "who teaches calculus", "free on friday", "monday"):
        assert {s["session_id"] for s in answer(q, week, NOW, week[0]).sessions} <= known
    assert answer("anything", [], NOW).intent == "no_timetable"


# ------------------------------------------------------------------ API

pytestmark_api = pytest.mark.mongodb


@pytestmark_api
async def test_dashboard_has_next_class_and_server_time(api):
    t = await student(api)
    await activate(api, t, "v4.pdf", V4())
    d = (await api.get("/dashboard", headers=bearer(t))).json()["data"]
    assert d["has_timetable"] and d["timezone"] == "Asia/Karachi" and d["server_time"]
    nc = d["next_class"]
    assert nc and nc["subject"] and nc["sections"] == ["BCS-FA26-1A"]
    assert nc["in_progress"] or nc["starts_at"] >= d["server_time"][:19]
    fri = (await api.get("/dashboard", params={"day": "Friday"}, headers=bearer(t))).json()["data"]
    labs = [x for x in fri["today_classes"] if x["class_type"] == "laboratory"]
    assert len(labs) == 1 and (labs[0]["start"], labs[0]["end"], labs[0]["consolidated"]) == ("13:30", "16:30", True)
    empty = await student(api)
    d = (await api.get("/dashboard", headers=bearer(empty))).json()["data"]
    assert not d["has_timetable"] and d["next_class"] is None and d["today_classes"] == []


@pytestmark_api
async def test_notifications_feed_from_real_records(api):
    t = await student(api)
    await activate(api, t, "v3.xlsx", vd.v3_bytes())
    u4 = await share(api, t, "v4.pdf", V4())  # a newer version, not decided yet
    from ai_engine.datasets.build_datasets import ROOT
    bad = ROOT / "negative/invoice_stationery.pdf"
    await share(api, t, bad.name, bad.read_bytes(), expect="invalid")
    n = (await api.get("/notifications", headers=bearer(t))).json()["data"]
    kinds = [x["kind"] for x in n]
    assert kinds[:5] == ["reminder"] * 5 and all(x["upcoming"] for x in n[:5])
    assert {"activated", "new_version", "invalid_file"} <= set(kinds)
    nv = next(x for x in n if x["kind"] == "new_version")
    assert nv["title"] == "New Timetable Version Detected" and nv["route"] == f"/processing?upload={u4}"
    inv = next(x for x in n if x["kind"] == "invalid_file")
    assert inv["title"] == "Invalid Timetable File" and bad.name in inv["body"]
    other = await student(api)
    assert (await api.get("/notifications", headers=bearer(other))).json()["data"] == []


@pytestmark_api
async def test_assistant_api_is_grounded_and_per_user(api):
    a, f = await student(api), await teacher(api, "Rab Nawaz")
    await activate(api, a, "v4.pdf", V4())
    r = await api.post("/assistant/ask", headers=bearer(a), json={"question": "Who teaches Programming Fundamentals?"})
    data = r.json()["data"]
    assert data["intent"] == "teacher_of" and "Dr. Rab Nawaz" in data["answer"] and data["grounded"]
    assert data["session_ids"]
    # the teacher has no active timetable yet: no answer from anyone else's data
    r = await api.post("/assistant/ask", headers=bearer(f), json={"question": "What is my next class?"})
    assert r.json()["data"]["intent"] == "no_timetable" and not r.json()["data"]["grounded"]
    assert (await api.post("/assistant/ask", json={"question": "next class"})).status_code == 401
    assert (await api.post("/assistant/ask", headers=bearer(a), json={"question": ""})).status_code == 422
