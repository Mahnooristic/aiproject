"""Phase 09: the timetable assistant answers the required questions from the user's OWN timetable only, and
never invents what the timetable does not contain. Real V-4 data: BCS-FA25-3B (has "Database Systems-Lab",
Monday 10:00-13:00 = two slots) and BCS-FA26-1A (has no database course)."""
from __future__ import annotations

import pytest

from app.modules.assistant.engine import answer
from app.modules.timetables.schedule import local_now, next_class
from database import C

from ..auth.conftest import bearer
from .test_dashboard_assistant import lectures, utc
from .test_versions_api import V4, activate, student, teacher

SUNDAY = utc(2026, 12, 13, 5, 0)  # Sunday 10:00 in Karachi: "tomorrow" is Monday
WEDNESDAY = utc(2026, 12, 9, 4, 0)  # Wednesday 09:00 in Karachi


def ask(q, section="BCS-FA25-3B", now=SUNDAY):
    week = lectures(section)
    return answer(q, week, local_now(now, "Asia/Karachi"), next_class(week, now, "Asia/Karachi")), week


def test_what_is_my_next_lecture():
    a, week = ask("What is my next lecture?")
    assert a.intent == "next_class"
    assert a.text == "Your next class is Monday 10:00–13:00: Database Systems-Lab (lab), CS LAB-2, Mamoona Alam."
    a, _ = ask("What is my next lecture?", now=WEDNESDAY)  # Wednesday 09:00: the 10:00 lecture
    assert a.text.startswith("Your next class is Wednesday 10:00–11:30: Database Systems, CS-2")


def test_how_many_classes_do_i_have_tomorrow():
    a, week = ask("How many classes do I have tomorrow?")
    monday = [s for s in week if s["day"] == "Monday"]
    assert a.intent == "count_day" and len(monday) == 3
    assert a.text.startswith("You have 3 classes tomorrow (Monday), including 1 lab:")
    assert [s["session_id"] for s in a.sessions] == [s["session_id"] for s in sorted(monday, key=lambda s: s["start"])]
    a, _ = ask("How many classes do I have tomorrow?", now=utc(2026, 12, 11, 5, 0))  # Friday -> Saturday
    assert a.text == "You have no classes tomorrow (Saturday)."


def test_what_time_is_my_database_lab():
    a, week = ask("What time is my Database Lab?")
    lab = next(s for s in week if s["subject"] == "Database Systems-Lab")
    assert a.intent == "when_subject" and [s["session_id"] for s in a.sessions] == [lab["session_id"]]
    assert a.text == "Database Systems-Lab: Monday 10:00–13:00: Database Systems-Lab (lab), CS LAB-2, Mamoona Alam."
    assert "11:30" not in a.text  # the two-slot lab is one class, not two


def test_which_room_is_my_next_class_in():
    a, _ = ask("Which room is my next class in?")
    assert a.intent == "next_class"
    assert a.text == "Your next class, Database Systems-Lab (Monday 10:00–13:00), is in CS LAB-2."
    week = lectures("BCS-FA25-3B")
    for s in week:
        s["room"] = None  # a timetable without rooms: say so, never guess one
    a = answer("Which room is my next class in?", week, local_now(SUNDAY, "Asia/Karachi"),
               next_class(week, SUNDAY, "Asia/Karachi"))
    assert a.text.endswith("has no room printed in the timetable.")


def test_show_my_friday_schedule():
    a, week = ask("Show my Friday schedule.")
    friday = sorted((s for s in week if s["day"] == "Friday"), key=lambda s: s["start"])
    assert a.intent == "day" and [s["session_id"] for s in a.sessions] == [s["session_id"] for s in friday]
    assert a.text.startswith("On Friday you have 2 classes: 10:00–13:00: Fundamentals of Digital Logic Design-Lab")


@pytest.mark.parametrize("question,missing", [
    ("What time is my Database Lab?", "database"),
    ("Who teaches Software Engineering?", "software engineering"),
    ("Where is my quantum physics class?", "quantum physics"),
])
def test_nothing_is_invented_for_courses_the_user_does_not_have(question, missing):
    a, week = ask(question, section="BCS-FA26-1A")
    assert a.intent == "not_found" and a.sessions == []
    assert f'I could not find "{missing}" in your timetable' in a.text
    # the only thing listed is the user's own course list (no time, room or teacher is made up)
    assert a.text.endswith(f"Your courses are: {', '.join(sorted({s['subject'] for s in week}))}.")
    assert "Database Systems" not in a.text

def test_spelling_variant_and_day_are_understood():
    a, _ = ask("where is my calculus class on friday")  # printed as "Calculas" in the timetable
    assert a.intent == "room_of" and [s["day"] for s in a.sessions] == ["Friday"]
    assert "Calculas and Analytic Geometry is in CS-2." in a.text


def test_every_cited_class_belongs_to_the_user():
    for section in ("BCS-FA25-3B", "BCS-FA26-1A"):
        week = lectures(section)
        mine = {s["session_id"] for s in week}
        for q in ("next lecture", "how many classes tomorrow", "database lab", "which room is my next class in",
                  "friday schedule", "labs", "who teaches data structures", "free on monday", "week"):
            a, _ = ask(q, section)
            assert {s["session_id"] for s in a.sessions} <= mine, (section, q)


# ------------------------------------------------------------------ API: data isolation

@pytest.mark.mongodb
async def test_assistant_api_answers_each_user_from_their_own_timetable_only(api, db):
    a = await student(api, batch="FA25", section="B")  # BCS-FA25-3B: has the Database lab
    b = await student(api)  # BCS-FA26-1A: no database course
    f = await teacher(api, "Mamoona Alam")  # no timetable activated
    await activate(api, a, "v4.pdf", V4())
    await activate(api, b, "v4.pdf", V4())

    async def q(t, text):
        r = await api.post("/assistant/ask", headers=bearer(t), json={"question": text})
        assert r.status_code == 200, r.text
        return r.json()["data"]

    ra = await q(a, "What time is my Database Lab?")
    assert ra["intent"] == "when_subject" and "Monday 10:00–13:00" in ra["answer"] and ra["grounded"]
    rb = await q(b, "What time is my Database Lab?")
    assert rb["intent"] == "not_found" and rb["session_ids"] == []
    assert "Database Systems" not in rb["answer"] and "Mamoona" not in rb["answer"]  # nothing of A's
    for t in (a, b):
        uid = t["user"]["id"]
        mine = {d["session_id"] async for d in db[C.LECTURES].find({"user_id": uid})}
        for text in ("What is my next lecture?", "How many classes do I have tomorrow?", "Show my Friday schedule.",
                     "Which room is my next class in?", "When are my labs?"):
            data = await q(t, text)
            assert set(data["session_ids"]) <= mine, (uid, text)
    rf = await q(f, "What time is my Database Lab?")
    assert rf["intent"] == "no_timetable" and rf["session_ids"] == [] and "10:00" not in rf["answer"]
