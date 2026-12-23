"""Phase 10: complete end-to-end journeys through the integrated system.

Each journey runs the REAL pieces in order: the Android share importer (Kotlin) copies the file WhatsApp shares
-> the app uploads it (`source=share`) to the FastAPI backend on the REAL MongoDB -> validation -> extraction
-> matching -> personal preview -> confirmation (atomic activation) -> schedule views -> the reminder plan is
handed to the REAL Kotlin reminder engine -> alarms -> an alarm fires -> the notification text -> reboot.

Stood in for (they need a phone): installing the APK, the Android permission dialog (the engine is told
"allowed" or "denied"), AlarmManager / NotificationManager (recorded), the WhatsApp app itself (a file served
the way WhatsApp's content provider serves it). See docs/REAL_DEVICE_TEST_PLAN.md for the on-device checks.
Documents: the real COMSATS V-4 PDF and the real negative samples of ai_engine/datasets; V-3 is derived from
V-4 (tests/timetables/versions_docs.py)."""
from __future__ import annotations

from pathlib import Path

import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from database import C

from ..auth.conftest import bearer
from ..timetables import versions_docs as vd
from ..timetables.test_versions_api import snapshot, student, teacher
from ..uploads.conftest import settle
from .phone import karachi

pytestmark = pytest.mark.mongodb

V4 = DATASETS / "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"
SUNDAY_10 = karachi("2026-12-13 10:00")  # the phone's clock during the journeys
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


async def upload_shared(api, t, record: dict, expect_refused: str | None = None) -> dict:
    """What the app does with a shared file: upload the private copy, then follow its status."""
    data = Path(record["path"]).read_bytes()
    r = await api.post("/uploads", headers=bearer(t), files={"file": (record["name"], data)},
                       data={"source": "share", "source_app": record["source_app"]})
    if expect_refused:
        assert r.status_code == 422 and r.json()["error"]["code"] == expect_refused, r.text
        return r.json()["error"]
    assert r.status_code in (200, 201), r.text
    await settle(api)
    up = (await api.get(f"/uploads/{r.json()['data']['id']}", headers=bearer(t))).json()["data"]
    assert up["sha256"] == record["sha256"]  # the bytes WhatsApp shared are the bytes the server checked
    return up


async def get(api, t, path, **params):
    r = await api.get(path, headers=bearer(t), params=params or None)
    assert r.status_code == 200, (path, r.text)
    return r.json()["data"]


async def plan_of(api, t):
    return await get(api, t, "/reminders/plan")


def sessions(tt):
    return [s for d in tt["week"] for s in d["sessions"]]


async def share_and_upload(api, t, phone, *files):
    acc, rej = phone.share_from_whatsapp(*files)
    assert not rej and len(acc) == len(files) and all(a["source_app"] == "com.whatsapp" for a in acc)
    return [await upload_shared(api, t, a) for a in acc]


# ---------------------------------------------------------------------------------------------- 1. student

async def test_complete_student_journey(api, db, phone):
    # 2. register as a student (BCS FA25 section B), verify the email, sign in
    t = await student(api, batch="FA25", section="B")
    uid = t["user"]["id"]
    me = await get(api, t, "/users/me")
    assert me["role"] == "student" and me["email_verified"] and me["student"]["section"] == "B"
    # 3. notification permission: granted on the phone (the engine checks it before scheduling)
    # 4-5. share the COMSATS timetable from WhatsApp; the share intent copies it privately
    [up] = await share_and_upload(api, t, phone, V4)
    # 6-7. validated as a COMSATS timetable and extracted
    assert (up["status"], up["source"], up["source_app"]) == ("extracted", "share", "com.whatsapp")
    v = up["validation"]
    assert (v["decision"], v["document_type"], v["title"]) == ("valid", "timetable", "Timetable verified")
    assert (v["semester"], v["version_label"], v["campus"]) == ("Fall 2026", "V-4", "Vehari")
    preview = await get(api, t, f"/uploads/{up['id']}/preview")
    ex = preview["extraction"]
    assert (ex["sections"], ex["pages"], ex["validation_passed"]) == (80, 80, True) and ex["labs_consolidated"] > 0
    # 8. matched to the student's department, batch and section
    m = await get(api, t, "/timetables/match", upload_id=up["id"])
    assert (m["kind"], m["status"], m["selected"]) == ("student", "matched", "BCS-FA25-3B")
    # 9. personal preview (draft): only this section's classes, the two-slot lab as ONE session
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    ss = sessions(d)
    assert d["status"] == "draft" and len(ss) == 14 and all("BCS-FA25-3B" in s["sections"] for s in ss)
    lab = [s for s in ss if s["subject"] == "Database Systems-Lab"]
    assert len(lab) == 1 and (lab[0]["day"], lab[0]["start"], lab[0]["end"]) == ("Monday", "10:00", "13:00")
    assert lab[0]["consolidated"] and len(lab[0]["slot_indices"]) == 2
    assert await db[C.LECTURES].count_documents({"user_id": uid}) == 0  # nothing personal before confirming
    # 10. confirm
    r = await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    assert r.status_code == 200 and r.json()["data"]["status"] == "active", r.text
    # 11. daily and weekly schedule, dashboard
    act = await get(api, t, "/timetables/active")
    assert act["id"] == d["id"] and [w["day"] for w in act["week"]] == WEEKDAYS
    dash = await get(api, t, "/dashboard", day="Monday")
    assert dash["has_timetable"] and dash["version_label"] == "V-4" and dash["reminders_scheduled"] == 14
    monday = sorted((x for x in ss if x["day"] == "Monday"), key=lambda x: x["start"])
    assert [c["subject"] for c in dash["today_classes"]] == [x["subject"] for x in monday]
    assert len(monday) == 3 and monday[0]["subject"] == "Database Systems-Lab"
    assert {x["id"] for x in sessions(act)} == {x["id"] for x in ss}  # the weekly view = what was confirmed
    # 12. 30-minute reminders: the plan goes to the phone's reminder engine
    plan = await plan_of(api, t)
    res, alarms = phone.sync(uid, plan, SUNDAY_10)
    assert (res["total"], res["scheduled"], res["merged"], res["invalid"]) == (14, 14, 0, 0)
    assert len({a.id for a in alarms}) == 14
    lab_alarms = [a for a in alarms if a.subject == "Database Systems-Lab"]
    assert [a.when for a in lab_alarms] == ["Monday 09:30"]  # one, 30 minutes before the lab
    assert not [a for a in alarms if a.when == "Monday 11:00"]  # never one for the second slot
    # the alarm fires on Monday 09:30: the notification
    outcome, notes, _ = phone.fire(lab_alarms[0].id, karachi("2026-12-14 09:30"))
    assert outcome == "POSTED" and len(notes) == 1
    assert notes[0]["title"] == "Upcoming Lecture" and notes[0]["channel"] == "lecture_reminders"
    assert notes[0]["text"] == "Your Database Systems-Lab starts in 30 minutes.\nRoom: CS LAB-2 | Time: 10:00 AM"
    assert notes[0]["session_id"] == lab[0]["id"]  # tapping it opens this lecture
    # reboot on Monday 12:00: every reminder is set again, today's lab is next week's now
    after = phone.reboot(karachi("2026-12-14 12:00"))
    assert len(after) == 14 and [a.when for a in after if a.subject == "Database Systems-Lab"] == ["Monday 09:30"]
    assert all(a.at > karachi("2026-12-14 12:00") for a in after)
    assert min(after, key=lambda a: a.at).when == "Monday 13:00"  # the next one: Software Engineering 13:30


async def test_permission_denied_then_granted(api, phone):
    t = await student(api, batch="FA25", section="B")
    [up] = await share_and_upload(api, t, phone, V4)
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
    await api.post(f"/timetables/{r.json()['data']['id']}/confirm", headers=bearer(t))
    plan = await plan_of(api, t)
    res, alarms = phone.sync(t["user"]["id"], plan, SUNDAY_10, denied=True)
    assert res["blocked"] == 14 and res["scheduled"] == 0 and alarms == []  # nothing without permission
    res, alarms = phone.sync(t["user"]["id"], plan, SUNDAY_10)  # allowed in Settings, app resumes
    assert res["scheduled"] == 14 and len(alarms) == 14


# ---------------------------------------------------------------------------------------------- 2. faculty

async def test_complete_faculty_journey_with_ambiguous_name(api, db, phone):
    # 1. register as faculty: "Muhammad Amjad" teaches in two departments in V-4
    t = await teacher(api, "Muhammad Amjad")
    uid = t["user"]["id"]
    # 3. share the timetable; 4. faculty entries extracted
    [up] = await share_and_upload(api, t, phone, V4)
    assert up["status"] == "extracted"
    # 5-6. registered name matched: two candidates, the teacher chooses (no silent guess)
    m = await get(api, t, "/timetables/match", upload_id=up["id"])
    assert (m["kind"], m["status"], m["multiple"]) == ("faculty", "needs_confirmation", True)
    assert {c["key"] for c in m["candidates"]} == {"muhammad amjad|ES", "muhammad amjad|MATH"}
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "confirmation_required"
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"],
                                                                      "keys": ["muhammad amjad|MATH"]})
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    # 7. preview: only the chosen teacher's classes, with the sections taught
    ss = sessions(d)
    assert ss and all(s["faculty_department"] == "MATH" for s in ss) and all(s["sections"] for s in ss)
    # 8. confirm
    assert (await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))).status_code == 200
    # 9. teaching schedule
    act = await get(api, t, "/timetables/active")
    assert act["role"] == "faculty" and len(sessions(act)) == len(ss)
    dash = await get(api, t, "/dashboard")
    assert dash["has_timetable"] and dash["labels"] == ["Dr. Muhammad Amjad (MATH)"]
    # 10. reminders: one per class taught
    plan = await plan_of(api, t)
    res, alarms = phone.sync(uid, plan, SUNDAY_10)
    assert res["scheduled"] == len(ss) == await db[C.LECTURES].count_documents({"user_id": uid}) == len(alarms)
    # the choice is remembered: the next upload matches directly
    m2 = await get(api, t, "/timetables/match", upload_id=up["id"])
    assert (m2["status"], m2["method"]) == ("matched", "alias")


async def test_faculty_labs_get_one_reminder_each(api, phone):
    t = await teacher(api, "Rab Nawaz")  # exact match; teaches two-slot labs
    [up] = await share_and_upload(api, t, phone, V4)
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
    d = r.json()["data"]
    await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    labs = [s for s in sessions(d) if s["class_type"] == "laboratory"]
    assert labs and all(s["consolidated"] for s in labs)
    _, alarms = phone.sync(t["user"]["id"], await plan_of(api, t), SUNDAY_10)
    for s in labs:
        mine = [a for a in alarms if a.class_start == s["start"] and a.when.startswith(s["day"])]
        assert len(mine) == 1, s  # one per lab, 30 minutes before its first slot
        h, mnt = map(int, s["start"].split(":"))
        assert mine[0].when == f"{s['day']} {(h * 60 + mnt - 30) // 60:02d}:{(h * 60 + mnt - 30) % 60:02d}"


# ---------------------------------------------------------------------------------------------- 3. invalid documents

CORRUPTED = V4.read_bytes()[:20_000]  # a PDF cut off in the middle (a broken download)


@pytest.mark.parametrize("name", ["assignment_programming_fundamentals.pdf", "sales_report.xlsx", "contacts.csv",
                                  "random_landscape_photo.jpg", "corrupted_timetable.pdf"])
async def test_invalid_documents_are_rejected_and_the_active_timetable_is_kept(api, db, phone, tmp_path, name):
    t = await student(api, batch="FA25", section="B")
    uid = t["user"]["id"]
    [up] = await share_and_upload(api, t, phone, V4)
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
    await api.post(f"/timetables/{r.json()['data']['id']}/confirm", headers=bearer(t))
    _, alarms_before = phone.sync(uid, await plan_of(api, t), SUNDAY_10)
    before = await snapshot(db, uid)
    active_id = (await get(api, t, "/timetables/active"))["id"]

    src = DATASETS / "negative" / name
    if name == "corrupted_timetable.pdf":
        src = tmp_path / name
        src.write_bytes(CORRUPTED)
    acc, rej = phone.share_from_whatsapp(src)
    assert not rej and len(acc) == 1  # the phone takes any supported file; the server decides
    if name == "corrupted_timetable.pdf":  # refused on upload: never stored, nothing to process
        err = await upload_shared(api, t, acc[0], expect_refused="corrupt_file")
        assert "damaged" in err["message"]
    else:
        bad = await upload_shared(api, t, acc[0])
        v = bad["validation"]
        assert (bad["status"], bad["activatable"], v["decision"], v["title"]) == (
            "invalid", False, "invalid", "Invalid Timetable File")
        assert v["message"].startswith("This file cannot be used to generate your timetable.")
        r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": bad["id"]})
        assert r.status_code in (409, 422) and r.json()["error"]["code"], r.text  # cannot become a timetable
        feed = await get(api, t, "/notifications")
        assert any(n["kind"] == "invalid_file" and n["route"] == f"/invalid?upload={bad['id']}" for n in feed)
    # the active timetable, lectures, reminders and dashboard are exactly as they were
    after = await snapshot(db, uid)
    for coll in (C.USER_TIMETABLES, C.LECTURES, C.REMINDERS, C.DASHBOARDS):
        assert after[coll] == before[coll], coll
    assert (await get(api, t, "/timetables/active"))["id"] == active_id
    res, alarms_after = phone.sync(uid, await plan_of(api, t), SUNDAY_10)
    assert res["kept"] == 14 and res["scheduled"] == res["cancelled"] == 0
    assert [(a.id, a.at) for a in alarms_after] == [(a.id, a.at) for a in alarms_before]


# ---------------------------------------------------------------------------------------------- 4. versions

async def test_version_workflow_v3_v4_cancel_then_replace(api, db, phone, tmp_path):
    a = await student(api)  # BCS-FA26-1A
    b = await student(api)  # same section, other student, same phone (shared family phone)
    v3 = tmp_path / "timetable_v3.xlsx"
    v3.write_bytes(vd.v3_bytes())

    async def activate_v3(t):
        [up] = await share_and_upload(api, t, phone, v3)
        r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
        tid = r.json()["data"]["id"]
        assert (await api.post(f"/timetables/{tid}/confirm", headers=bearer(t))).status_code == 200
        return tid

    a_v3, b_v3 = await activate_v3(a), await activate_v3(b)
    _, alarms_a = phone.sync(a["user"]["id"], await plan_of(api, a), SUNDAY_10)
    _, alarms_all = phone.sync(b["user"]["id"], await plan_of(api, b), SUNDAY_10)
    b_alarms = {(x.id, x.at) for x in alarms_all if x.user == b["user"]["id"]}
    b_before = await snapshot(db, b["user"]["id"])
    a_lectures_v3 = {(x["day"], x["start"], x["subject"]) async for x in db[C.LECTURES].find({"user_id": a["user"]["id"]})}

    # upload V-4, compare, CANCEL: V-3 stays active
    [u4] = await share_and_upload(api, a, phone, V4)
    r = await api.post("/timetables/drafts", headers=bearer(a), json={"upload_id": u4["id"]})
    d4 = r.json()["data"]
    assert d4["version_check"]["kind"] == "new_version"
    cmp = await get(api, a, f"/timetables/{d4['id']}/comparison")
    assert cmp["current"]["label"] == "Fall 2026 V-3" and cmp["incoming"]["label"] == "Fall 2026 V-4"
    assert cmp["title"] == "New Timetable Version Detected" and cmp["actions"] == ["replace", "keep", "cancel"]
    assert cmp["differences"]["available"] and cmp["differences"]["total_changes"] > 0
    r = await api.post(f"/timetables/{d4['id']}/cancel", headers=bearer(a))
    assert r.status_code == 200, r.text
    assert (await get(api, a, "/timetables/active"))["id"] == a_v3
    assert (await get(api, a, "/dashboard"))["version_label"] == "V-3"

    # upload V-4 AGAIN and confirm the replacement
    [u4b] = await share_and_upload(api, a, phone, V4)
    r = await api.post("/timetables/drafts", headers=bearer(a), json={"upload_id": u4b["id"]})
    d4b = r.json()["data"]
    old_reminders = {x["_id"] async for x in db[C.REMINDERS].find({"user_id": a["user"]["id"], "status": "scheduled"})}
    r = await api.post(f"/timetables/{d4b['id']}/confirm", headers=bearer(a))
    assert r.status_code == 200, r.text
    # V-4 active, V-3 archived
    assert (await get(api, a, "/timetables/active"))["id"] == d4b["id"]
    hist = {h["id"]: h["status"] for h in await get(api, a, "/timetables/history")}
    assert hist[a_v3] == "archived" and hist[d4b["id"]] == "active"
    # personal lectures updated to V-4
    a_lectures_v4 = {(x["day"], x["start"], x["subject"]) async for x in db[C.LECTURES].find({"user_id": a["user"]["id"]})}
    assert a_lectures_v4 != a_lectures_v3 and len(a_lectures_v4) == d4b["session_count"]
    # A's old reminders cancelled, new ones scheduled; B's records untouched
    for rid in old_reminders:
        doc = await db[C.REMINDERS].find_one({"_id": rid})
        assert doc["status"] == "cancelled" and doc["cancelled_reason"] == "timetable_replaced"
    assert await db[C.REMINDERS].count_documents({"user_id": a["user"]["id"], "status": "scheduled"}) == d4b["session_count"]
    assert await snapshot(db, b["user"]["id"]) == b_before
    assert (await get(api, b, "/timetables/active"))["id"] == b_v3
    # on the phone: A's removed classes cancelled, new ones set, B's alarms identical
    res, alarms = phone.sync(a["user"]["id"], await plan_of(api, a), SUNDAY_10)
    assert res["total"] == d4b["session_count"] and res["cancelled"] > 0 and res["scheduled"] > 0
    assert set(res["cancelled_ids"]) <= {x.id for x in alarms_a}  # only A's alarms were cancelled
    assert {(x.id, x.at) for x in alarms if x.user == b["user"]["id"]} == b_alarms


# ---------------------------------------------------------------------------------------------- 5. isolation

async def test_users_are_isolated(api, db, phone, tmp_path):
    a = await student(api)  # BCS-FA26-1A
    b = await student(api, batch="FA25", section="B")  # BCS-FA25-3B
    f = await teacher(api, "Rab Nawaz")
    tids = {}
    for who, t in (("a", a), ("b", b), ("f", f)):
        [up] = await share_and_upload(api, t, phone, V4)
        r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
        tids[who] = (up["id"], r.json()["data"]["id"])
        assert (await api.post(f"/timetables/{tids[who][1]}/confirm", headers=bearer(t))).status_code == 200
    ta = {s["subject"] for s in sessions(await get(api, a, "/timetables/active"))}
    tb = {s["subject"] for s in sessions(await get(api, b, "/timetables/active"))}
    assert ta != tb and "Database Systems-Lab" in tb and "Database Systems-Lab" not in ta  # separate timetables

    snap_b, snap_f = await snapshot(db, b["user"]["id"]), await snapshot(db, f["user"]["id"])
    # update A (replace V-4 with V-3): B and the teacher are unchanged
    v3 = tmp_path / "timetable_v3.xlsx"
    v3.write_bytes(vd.v3_bytes())
    [u3] = await share_and_upload(api, a, phone, v3)
    r = await api.post("/timetables/drafts", headers=bearer(a), json={"upload_id": u3["id"]})
    d3 = r.json()["data"]
    assert (await api.post(f"/timetables/{d3['id']}/confirm", headers=bearer(a),
                           json={"accept_older": True})).status_code == 200
    assert await snapshot(db, b["user"]["id"]) == snap_b and await snapshot(db, f["user"]["id"]) == snap_f

    # update the teacher (share again, confirm): both students unchanged
    snap_a = await snapshot(db, a["user"]["id"])
    [uf] = await share_and_upload(api, f, phone, v3)
    r = await api.post("/timetables/drafts", headers=bearer(f), json={"upload_id": uf["id"]})
    assert r.status_code == 201, r.text
    assert (await api.post(f"/timetables/{r.json()['data']['id']}/confirm", headers=bearer(f),
                           json={"accept_older": True})).status_code == 200
    assert await snapshot(db, a["user"]["id"]) == snap_a and await snapshot(db, b["user"]["id"]) == snap_b

    # unauthorized requests: no token, and B using A's ids
    a_upload, a_tid = tids["a"]
    for method, path in [("GET", "/timetables/active"), ("GET", "/reminders/plan"), ("GET", "/dashboard"),
                         ("GET", f"/uploads/{a_upload}"), ("POST", "/assistant/ask")]:
        r = await api.request(method, path, json={"question": "next class"} if method == "POST" else None)
        assert r.status_code == 401, (method, path)
    for method, path, body in [("GET", f"/uploads/{a_upload}", None), ("GET", f"/uploads/{a_upload}/preview", None),
                               ("GET", f"/timetables/{a_tid}", None), ("GET", f"/timetables/{d3['id']}/comparison", None),
                               ("POST", f"/timetables/{d3['id']}/confirm", None),
                               ("POST", "/timetables/drafts", {"upload_id": a_upload}),
                               ("GET", "/timetables/version-check?upload_id=" + a_upload, None)]:
        r = await api.request(method, path, headers=bearer(b), json=body)
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text)
    assert (await get(api, a, "/timetables/active"))["id"] == d3["id"]  # B's attempts changed nothing


# ---------------------------------------------------------------------------------------------- 6. labs

async def test_labs_one_reminder_separate_classes_two(api, phone):
    lab_student = await student(api, batch="FA25", section="B")  # Monday 10:00-13:00 Database Systems-Lab
    lecture_student = await student(api)  # BCS-FA26-1A: Tuesday 08:30-10:00 and 10:00-11:30, two classes
    for t in (lab_student, lecture_student):
        [up] = await share_and_upload(api, t, phone, V4)
        r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": up["id"]})
        await api.post(f"/timetables/{r.json()['data']['id']}/confirm", headers=bearer(t))
    _, alarms = phone.sync(lab_student["user"]["id"], await plan_of(api, lab_student), SUNDAY_10)
    monday = sorted(a.when for a in alarms if a.when.startswith("Monday"))
    assert "Monday 09:30" in monday and "Monday 11:00" not in monday
    assert [a.subject for a in alarms if a.when == "Monday 09:30"] == ["Database Systems-Lab"]

    _, alarms = phone.sync(lecture_student["user"]["id"], await plan_of(api, lecture_student), SUNDAY_10)
    tuesday = {a.when: a.subject for a in alarms if a.user == lecture_student["user"]["id"]
               and a.when.startswith("Tuesday")}
    assert tuesday["Tuesday 08:00"] == "Functional English"  # 08:30 class
    assert tuesday["Tuesday 09:30"] == "Programming Fundamentals"  # 10:00 class, right after: its own reminder
