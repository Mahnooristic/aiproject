"""Phase 07: per-user timetable version management against the REAL MongoDB (replica set, transactions).

Documents: the real V-4 PDF, and V-3 / Spring 2027 / unlabelled versions derived from it (versions_docs.py)."""
from __future__ import annotations

import asyncio
import itertools

import pymupdf
import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from app.modules.timetables import activation
from database import C

from ..auth.conftest import bearer, login, register
from ..uploads.conftest import settle
from . import versions_docs as vd

pytestmark = pytest.mark.mongodb
_seq = itertools.count(800)


async def student(api, *, program="BCS", batch="FA26", section="A"):
    n = next(_seq)
    return await login(api, await register(api, "student", program=program, batch=batch, section=section,
                                           registration_number=f"{batch}-{program}-{n:03d}"))


async def teacher(api, name="Rab Nawaz"):
    return await login(api, await register(api, "faculty", full_name=name, department="Computer Science"))


async def share(api, t, name: str, data: bytes, expect="extracted") -> str:
    r = await api.post("/uploads", headers=bearer(t), files={"file": (name, data)})
    assert r.status_code in (200, 201), r.text
    await settle(api)
    uid = r.json()["data"]["id"]
    st = (await api.get(f"/uploads/{uid}", headers=bearer(t))).json()["data"]["status"]
    assert st == expect, st
    return uid


V4 = lambda: vd.FULL.read_bytes()  # noqa: E731


async def draft(api, t, uid, keys=None):
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": uid, **({"keys": keys} if keys else {})})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def replace(api, t, tid, expect=200, **flags):
    r = await api.post(f"/timetables/{tid}/confirm", headers=bearer(t), json=flags or None)
    assert r.status_code == expect, r.text
    return r.json()["data"] if expect == 200 else r.json()["error"]


async def activate(api, t, name, data):
    uid = await share(api, t, name, data)
    d = await draft(api, t, uid)
    await replace(api, t, d["id"], **({"switch_semester": True, "accept_older": True, "accept_unknown": True}
                                      if d["version_check"]["requires"] else {}))
    return uid, d


async def snapshot(db, user_id):
    out = {}
    for coll in (C.USER_TIMETABLES, C.LECTURES, C.REMINDERS, C.DASHBOARDS, C.TIMETABLE_VERSIONS):
        out[coll] = sorted([d async for d in db[coll].find({"user_id": user_id})], key=lambda d: d["_id"])
    return out


async def active(api, t):
    r = await api.get("/timetables/active", headers=bearer(t))
    return r.json()["data"] if r.status_code == 200 else None


# ------------------------------------------------------------------ first activation

async def test_first_activation_creates_lectures_reminders_dashboard_and_history(api, db):
    t = await student(api)
    uid = await share(api, t, "timetable_v3.xlsx", vd.v3_bytes())
    vc = (await api.get("/timetables/version-check", params={"upload_id": uid}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "first" and vc["current"] is None and vc["incoming"]["label"] == "Fall 2026 V-3"
    d = await draft(api, t, uid)
    assert d["version_check"]["kind"] == "first" and d["version_check"]["actions"] == ["replace", "cancel"]
    a = await replace(api, t, d["id"])
    assert a["status"] == "active" and a["filename"] == "timetable_v3.xlsx"
    uid_ = t["user"]["id"]
    assert await db[C.LECTURES].count_documents({"user_id": uid_}) == d["session_count"] == 11
    rems = [r async for r in db[C.REMINDERS].find({"user_id": uid_, "status": "scheduled"})]
    assert len(rems) == 11  # one per class
    labs = [r for r in rems if r["class_type"] == "laboratory"]
    assert len(labs) == 2  # this section has two labs in the week; each is ONE reminder
    lab = [r for r in labs if r["class_day"] == "Friday"]
    assert len(lab) == 1 and (lab[0]["class_day"], lab[0]["class_start"], lab[0]["remind_at"]) == ("Friday", "13:30", "13:00")
    assert not [r for r in rems if r["class_day"] == "Friday" and r["class_start"] == "15:00"]  # lab = ONE reminder
    dash = (await api.get("/dashboard", params={"day": "Friday"}, headers=bearer(t))).json()["data"]
    assert dash["has_timetable"] and dash["version_label"] == "V-3" and dash["revision"] == 1
    assert dash["reminders_scheduled"] == 11 and dash["today"] == "Friday" and dash["today_classes"]
    assert dash["next_reminder"] is not None and dash["pending_review_id"] is None
    reg = (await api.get("/timetables/versions", headers=bearer(t))).json()["data"]
    assert reg[0]["upload_id"] == uid and reg[0]["decision"] == "activated" and reg[0]["detected"] == "first"
    for k in ("filename", "university", "semester", "version_label", "uploaded_at", "sha256", "content_fingerprint",
              "validation_status", "extraction_id"):
        assert reg[0][k], k


# ------------------------------------------------------------------ new version: Replace / Keep / Cancel

async def test_new_version_detected_with_differences_then_replace(api, db):
    t = await student(api)
    u3, d3 = await activate(api, t, "timetable_v3.xlsx", vd.v3_bytes())
    old_rem = {r["_id"] async for r in db[C.REMINDERS].find({"user_id": t["user"]["id"], "status": "scheduled"})}
    u4 = await share(api, t, "CUI timetable.pdf", V4())
    vc = (await api.get("/timetables/version-check", params={"upload_id": u4}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "new_version" and vc["title"] == "New Timetable Version Detected"
    assert vc["lines"] == ["Your current timetable is Fall 2026 V-3.", "The new document appears to be Fall 2026 V-4.",
                           "If you continue, your personal timetable will be updated."]
    assert vc["actions"] == ["replace", "keep", "cancel"]
    d4 = await draft(api, t, u4)
    diff = d4["version_check"]["differences"]
    ch = vd.v3_changes()
    assert [x["subject"] for x in diff["added"]] == [ch["missing_in_v3"].subject]
    assert [c["subject"] for c in diff["changed"]] == [ch["room_changed"].subject]
    assert diff["changed"][0]["fields"] == {"room": {"old": "CS-99", "new": ch["room_changed"].room}}
    assert [c["subject"] for c in diff["moved"]] == [ch["moved"].subject]
    assert diff["moved"][0]["new"]["start"] == ch["moved"].start and diff["removed"] == []
    assert diff["unchanged"] == 9 and diff["total_changes"] == 3
    # nothing changed yet
    assert (await active(api, t))["id"] == d3["id"]
    # Replace Timetable
    a = await replace(api, t, d4["id"])
    assert a["status"] == "active" and a["replaces"] == d3["id"] and a["version_label"] == "V-4"
    old = (await api.get(f"/timetables/{d3['id']}", headers=bearer(t))).json()["data"]
    assert old["status"] == "archived" and old["archived_reason"] == "replaced" and old["replaced_by"] == d4["id"]
    assert old["session_count"] == 11  # history preserved as it was
    uid_ = t["user"]["id"]
    lect = [x async for x in db[C.LECTURES].find({"user_id": uid_})]
    assert len(lect) == 12 and {x["timetable_id"] for x in lect} == {d4["id"]}
    cancelled = {r["_id"]: r async for r in db[C.REMINDERS].find({"user_id": uid_, "status": "cancelled"})}
    assert set(cancelled) == old_rem and all(r["cancelled_reason"] == "timetable_replaced" for r in cancelled.values())
    new_rem = [r async for r in db[C.REMINDERS].find({"user_id": uid_, "status": "scheduled"})]
    assert len(new_rem) == 12 and {r["timetable_id"] for r in new_rem} == {d4["id"]}
    dash = (await api.get("/dashboard", headers=bearer(t))).json()["data"]
    assert (dash["version_label"], dash["active_timetable_id"], dash["revision"]) == ("V-4", d4["id"], 2)
    reg = {r["upload_id"]: r for r in (await api.get("/timetables/versions", headers=bearer(t))).json()["data"]}
    assert reg[u3]["decision"] == "archived" and reg[u4]["decision"] == "activated" and reg[u4]["detected"] == "new_version"
    hist = (await api.get("/timetables/history", headers=bearer(t))).json()["data"]
    assert [(h["version_label"], h["status"]) for h in hist] == [("V-4", "active"), ("V-3", "archived")]


@pytest.mark.parametrize("action,status,decision", [("keep", "declined", "kept_current"),
                                                    ("cancel", "cancelled", "cancelled")])
async def test_keep_current_and_cancel_change_nothing(api, db, action, status, decision):
    t = await student(api)
    _, d3 = await activate(api, t, "v3.xlsx", vd.v3_bytes())
    u4 = await share(api, t, "v4.pdf", V4())
    d4 = await draft(api, t, u4)
    before = await snapshot(db, t["user"]["id"])
    r = await api.post(f"/timetables/{d4['id']}/{action}", headers=bearer(t))
    assert r.status_code == 200 and r.json()["data"]["status"] == status
    after = await snapshot(db, t["user"]["id"])
    for coll in (C.LECTURES, C.REMINDERS, C.DASHBOARDS):
        assert before[coll] == after[coll], coll
    assert (await active(api, t))["id"] == d3["id"]
    reg = {x["upload_id"]: x for x in (await api.get("/timetables/versions", headers=bearer(t))).json()["data"]}
    assert reg[u4]["decision"] == decision
    assert (await replace(api, t, d4["id"], expect=409))["code"] == "not_draft"


# ------------------------------------------------------------------ duplicates

async def test_duplicate_upload_and_same_content_under_another_name(api, db):
    t = await student(api)
    u4, d4 = await activate(api, t, "timetable.pdf", V4())
    # identical bytes again (another name): the upload is the same file
    r = await api.post("/uploads", headers=bearer(t), files={"file": ("copy of timetable.pdf", V4())})
    again = r.json()["data"]
    assert again["duplicate"] is True and again["id"] == u4
    vc = (await api.get("/timetables/version-check", params={"upload_id": u4}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "duplicate" and vc["same_file"] and not vc["replace_allowed"]
    assert vc["actions"] == ["keep", "cancel"]
    d = await draft(api, t, u4)
    assert (await replace(api, t, d["id"], expect=409))["code"] == "already_active"
    # the same timetable re-saved as a different file (different bytes, same content) under a new name
    doc = pymupdf.open(vd.FULL)
    resaved = doc.tobytes(garbage=4, deflate=True, clean=True)
    assert resaved != V4()
    u2 = await share(api, t, "Timetable FINAL (2).pdf", resaved)
    assert u2 != u4
    vc = (await api.get("/timetables/version-check", params={"upload_id": u2}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "same_content" and vc["filename_differs"] and not vc["replace_allowed"]
    assert vc["incoming"]["content_fingerprint"] == vc["current"]["content_fingerprint"]
    assert vc["incoming"]["sha256"] != vc["current"]["sha256"]
    d2 = await draft(api, t, u2)
    assert d2["version_check"]["kind"] == "same_content"
    assert (await replace(api, t, d2["id"], expect=409))["code"] == "already_active"
    assert (await active(api, t))["id"] == d4["id"]


async def test_filename_alone_never_decides(api):
    """A file NAMED like a new version but containing the same timetable is not a new version."""
    t = await student(api)
    await activate(api, t, "v4.pdf", V4())
    doc = pymupdf.open(vd.FULL)
    uid = await share(api, t, "Timetable Fall-2026 V-9 FINAL.pdf", doc.tobytes(garbage=3, deflate=True))
    vc = (await api.get("/timetables/version-check", params={"upload_id": uid}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "same_content" and vc["incoming"]["version_label"] == "V-4"


# ------------------------------------------------------------------ older, different semester, unknown, invalid

async def test_older_version_needs_explicit_confirmation(api):
    t = await student(api)
    _, d4 = await activate(api, t, "v4.pdf", V4())
    u3 = await share(api, t, "v3.xlsx", vd.v3_bytes())
    d3 = await draft(api, t, u3)
    vc = d3["version_check"]
    assert vc["kind"] == "older_version" and vc["requires"] == {"accept_older": True}
    assert vc["lines"][1] == "The new document appears to be Fall 2026 V-3, which is older than yours."
    err = await replace(api, t, d3["id"], expect=409)
    assert err["code"] == "older_version_confirmation_required"
    assert (await active(api, t))["id"] == d4["id"]
    a = await replace(api, t, d3["id"], accept_older=True)
    assert a["status"] == "active"
    old = (await api.get(f"/timetables/{d4['id']}", headers=bearer(t))).json()["data"]
    assert old["status"] == "archived" and old["archived_reason"] == "older_restored"


async def test_different_semester_asks_and_never_overwrites(api, db):
    t = await student(api)
    _, fall = await activate(api, t, "fall.pdf", V4())
    us = await share(api, t, "spring.xlsx", vd.spring_bytes())
    ds = await draft(api, t, us)
    vc = ds["version_check"]
    assert vc["kind"] == "different_semester" and vc["title"] == "Different Semester Detected"
    assert vc["lines"][:2] == ["Your current timetable is for Fall 2026.",
                               "The new document is for Spring 2027 (a later semester)."]
    assert ds["match"]["keys"] == ["BCS-FA26-2A"]
    err = await replace(api, t, ds["id"], expect=409)
    assert err["code"] == "semester_switch_required"
    assert (await active(api, t))["id"] == fall["id"]
    await replace(api, t, ds["id"], switch_semester=True)
    act = await active(api, t)
    assert act["id"] == ds["id"] and act["semester"] == "Spring 2027"
    kept = (await api.get(f"/timetables/{fall['id']}", headers=bearer(t))).json()["data"]
    assert kept["status"] == "archived" and kept["archived_reason"] == "semester_switch"
    assert kept["semester"] == "Fall 2026" and kept["session_count"] == fall["session_count"]  # not overwritten
    hist = (await api.get("/timetables/history", headers=bearer(t))).json()["data"]
    assert [h["semester"] for h in hist] == ["Spring 2027", "Fall 2026"]


async def test_unknown_version_needs_explicit_confirmation(api):
    t = await student(api)
    _, d4 = await activate(api, t, "v4.pdf", V4())
    uu = await share(api, t, "timetable.xlsx", vd.unlabelled_bytes())
    du = await draft(api, t, uu)
    assert du["version_check"]["kind"] == "unknown_version"
    assert du["version_check"]["differences"]["total_changes"] == 1  # the one room that differs
    assert (await replace(api, t, du["id"], expect=409))["code"] == "unknown_version_confirmation_required"
    assert (await replace(api, t, du["id"], accept_unknown=True))["status"] == "active"


async def test_invalid_file_is_reported_and_cannot_be_used(api, db):
    t = await student(api)
    _, d4 = await activate(api, t, "v4.pdf", V4())
    p = DATASETS / "negative/invoice_stationery.pdf"
    bad = await share(api, t, p.name, p.read_bytes(), expect="invalid")
    vc = (await api.get("/timetables/version-check", params={"upload_id": bad}, headers=bearer(t))).json()["data"]
    assert vc["kind"] == "invalid" and vc["title"] == "Invalid Timetable File" and not vc["replace_allowed"]
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": bad})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_extracted"
    reg = {x["upload_id"]: x for x in (await api.get("/timetables/versions", headers=bearer(t))).json()["data"]}
    assert reg[bad]["validation_status"] == "invalid" and reg[bad]["detected"] == "invalid"
    assert (await active(api, t))["id"] == d4["id"]


# ------------------------------------------------------------------ isolation

async def test_activation_is_individual_even_with_the_same_pdf(api, db):
    a, b = await student(api), await student(api)
    f = await teacher(api, "Rab Nawaz")
    for u in (a, b, f):
        await activate(api, u, "v3.xlsx", vd.v3_bytes())
    before_b = await snapshot(db, b["user"]["id"])
    before_f = await snapshot(db, f["user"]["id"])
    # everybody shares the same V-4 PDF; only A replaces
    ua, ub, uf = (await share(api, a, "v4.pdf", V4()), await share(api, b, "v4.pdf", V4()),
                  await share(api, f, "v4.pdf", V4()))
    da = await draft(api, a, ua)
    await replace(api, a, da["id"])
    assert (await active(api, a))["version_label"] == "V-4"
    after_b = await snapshot(db, b["user"]["id"])
    after_f = await snapshot(db, f["user"]["id"])
    # B and the teacher only gained the registry record of their own V-4 upload; nothing else changed
    for coll in (C.USER_TIMETABLES, C.LECTURES, C.REMINDERS, C.DASHBOARDS):
        assert before_b[coll] == after_b[coll], coll
        assert before_f[coll] == after_f[coll], coll
    assert (await active(api, b))["version_label"] == "V-3" and (await active(api, f))["version_label"] == "V-3"
    for u, up in ((b, ub), (f, uf)):  # their own check still compares with THEIR V-3
        vc = (await api.get("/timetables/version-check", params={"upload_id": up}, headers=bearer(u))).json()["data"]
        assert vc["kind"] == "new_version" and vc["current"]["version_label"] == "V-3"
    # B cannot see, compare, keep or replace A's timetables
    for method, path in [("GET", f"/timetables/{da['id']}/comparison"), ("POST", f"/timetables/{da['id']}/keep"),
                         ("POST", f"/timetables/{da['id']}/confirm")]:
        assert (await api.request(method, path, headers=bearer(b))).status_code == 404
    assert (await api.get("/timetables/version-check", params={"upload_id": ua}, headers=bearer(b))).status_code == 404
    # each user's dashboard reflects only themselves
    assert (await api.get("/dashboard", headers=bearer(b))).json()["data"]["version_label"] == "V-3"
    assert (await api.get("/dashboard", headers=bearer(a))).json()["data"]["version_label"] == "V-4"


# ------------------------------------------------------------------ atomic replacement

@pytest.mark.parametrize("step", [1, 2, 3, 4, 5, 6, 7])
async def test_failure_at_any_step_leaves_the_old_timetable_and_reminders_valid(api, db, monkeypatch, step):
    t = await student(api)
    _, d3 = await activate(api, t, "v3.xlsx", vd.v3_bytes())
    u4 = await share(api, t, "v4.pdf", V4())
    d4 = await draft(api, t, u4)
    before = await snapshot(db, t["user"]["id"])
    monkeypatch.setattr(activation, "_FAULT_AFTER_STEP", step)
    r = await api.post(f"/timetables/{d4['id']}/confirm", headers=bearer(t))
    assert r.status_code == 500
    after = await snapshot(db, t["user"]["id"])
    assert before == after  # every write of the failed activation was rolled back
    assert (await active(api, t))["id"] == d3["id"]
    assert (await api.get(f"/timetables/{d4['id']}", headers=bearer(t))).json()["data"]["status"] == "draft"
    monkeypatch.setattr(activation, "_FAULT_AFTER_STEP", None)
    assert (await replace(api, t, d4["id"]))["status"] == "active"  # and it can be retried


async def test_without_transactions_activation_is_refused_and_nothing_changes(api, db, monkeypatch):
    t = await student(api)
    _, d3 = await activate(api, t, "v3.xlsx", vd.v3_bytes())
    d4 = await draft(api, t, await share(api, t, "v4.pdf", V4()))
    before = await snapshot(db, t["user"]["id"])

    async def no():
        return False
    monkeypatch.setattr(activation, "supports_transactions", no)
    err = await replace(api, t, d4["id"], expect=503)
    assert err["code"] == "transactions_unavailable"
    assert before == await snapshot(db, t["user"]["id"])


async def test_concurrent_replace_activates_once(api, db):
    t = await student(api)
    await activate(api, t, "v3.xlsx", vd.v3_bytes())
    d4 = await draft(api, t, await share(api, t, "v4.pdf", V4()))
    rs = await asyncio.gather(*[api.post(f"/timetables/{d4['id']}/confirm", headers=bearer(t)) for _ in range(3)])
    assert sorted(r.status_code for r in rs) == [200, 409, 409]
    uid = t["user"]["id"]
    assert await db[C.USER_TIMETABLES].count_documents({"user_id": uid, "status": "active"}) == 1
    assert await db[C.REMINDERS].count_documents({"user_id": uid, "status": "scheduled"}) == 12
    assert await db[C.LECTURES].count_documents({"user_id": uid}) == 12
