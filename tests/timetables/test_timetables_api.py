"""Phase 06: personal timetable matching, review, edit, confirm and cancel through the API, against the REAL
MongoDB, with the real COMSATS timetable going through upload -> validation -> extraction first."""
from __future__ import annotations

import itertools

import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from database import C

from ..auth.conftest import PASSWORD, bearer, login, register
from ..uploads.conftest import settle

pytestmark = pytest.mark.mongodb
FULL = "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"
PAGE1 = "positive/comsats_bcs_fa26_1a_page.pdf"  # one page: BCS-FA26-1A


_seq = itertools.count(500)


async def student(api, *, program="BCS", batch="FA26", section="A", **over):
    n = next(_seq)
    body = dict(program=program, batch=batch, section=section, registration_number=f"{batch}-{program}-{n:03d}")
    body.update(over)
    return await login(api, await register(api, "student", **body))


async def teacher(api, full_name, department="Computer Science"):
    return await login(api, await register(api, "faculty", full_name=full_name, department=department))


async def upload(api, t, rel=FULL) -> str:
    p = DATASETS / rel
    r = await api.post("/uploads", headers=bearer(t), files={"file": (p.name, p.read_bytes())})
    assert r.status_code in (200, 201), r.text
    await settle(api)
    uid = r.json()["data"]["id"]
    st = (await api.get(f"/uploads/{uid}", headers=bearer(t))).json()["data"]["status"]
    assert st == "extracted", st
    return uid


async def match(api, t, uid):
    r = await api.get("/timetables/match", params={"upload_id": uid}, headers=bearer(t))
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def draft(api, t, uid, keys=None, expect=201):
    r = await api.post("/timetables/drafts", headers=bearer(t), json={"upload_id": uid, **({"keys": keys} if keys else {})})
    assert r.status_code == expect, r.text
    return r.json()["data"] if expect == 201 else r.json()["error"]


def sessions(tt):
    return [s for d in tt["week"] for s in d["sessions"]]


async def test_student_match_review_edit_confirm(api, db):
    t = await student(api, program="BCS", batch="FA26", section="A")
    uid = await upload(api, t, PAGE1)
    m = await match(api, t, uid)
    assert (m["kind"], m["status"], m["selected"]) == ("student", "matched", "BCS-FA26-1A")
    d = await draft(api, t, uid)
    assert d["status"] == "draft" and d["match"]["keys"] == ["BCS-FA26-1A"] and d["session_count"] == 12
    assert [x["day"] for x in d["week"]] == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    lab = [s for s in sessions(d) if s["day"] == "Friday" and s["class_type"] == "laboratory"]
    assert len(lab) == 1 and (lab[0]["start"], lab[0]["end"], lab[0]["consolidated"]) == ("13:30", "16:30", True)
    assert lab[0]["subject"] and lab[0]["faculty"] == "Dr. Rab Nawaz" and lab[0]["room"] == "CS LAB-2"
    # nothing is active before confirmation
    r = await api.get("/timetables/active", headers=bearer(t))
    assert r.status_code == 404 and r.json()["error"]["code"] == "no_active_timetable"
    # edit supported fields
    sid = lab[0]["id"]
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"room": "CS LAB-9"})
    s = next(x for x in sessions(r.json()["data"]) if x["id"] == sid)
    assert s["room"] == "CS LAB-9" and s["edited_fields"] == ["room"] and s["original"] == {"room": "CS LAB-2"}
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"room": "CS LAB-2"})
    assert next(x for x in sessions(r.json()["data"]) if x["id"] == sid)["edited_fields"] == []  # edited back
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"faculty": ""})
    assert next(x for x in sessions(r.json()["data"]) if x["id"] == sid)["faculty"] is None
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"subject": " "})
    assert r.status_code == 422
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"start": "07:00"})
    assert r.status_code == 422  # times are not editable
    # confirm
    r = await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    assert r.status_code == 200 and r.json()["data"]["status"] == "active" and r.json()["data"]["edited"] is True
    act = (await api.get("/timetables/active", params={"day": "Friday"}, headers=bearer(t))).json()["data"]
    assert act["id"] == d["id"] and [x["day"] for x in act["week"]] == ["Friday"]
    assert all(s["day"] == "Friday" for s in sessions(act))
    r = await api.patch(f"/timetables/{d['id']}/sessions/{sid}", headers=bearer(t), json={"room": "X"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_draft"
    # the shared extraction was not modified by the edits
    raw = await db[C.UPLOADS].find_one({"_id": uid})
    shared = await db[C.EXTRACTED_TIMETABLES].find_one({"_id": raw["extraction_id"]})
    printed = [x for x in shared["result"]["sections"][0]["lectures"] if x["day"] == "Friday" and x["start"] == "13:30"]
    assert printed[0]["room"] == "CS LAB-2" and printed[0]["faculty"]["raw"] == "Dr.Rab Nawaz(CS)"


async def test_no_section_in_profile_requires_a_choice_among_offered_sections(api):
    t = await student(api, program="BCS", batch="SP25", section=None)
    uid = await upload(api, t)
    m = await match(api, t, uid)
    assert m["status"] == "needs_confirmation" and {c["key"] for c in m["candidates"]} == {"BCS-SP25-4A", "BCS-SP25-4B"}
    err = await draft(api, t, uid, expect=409)
    assert err["code"] == "confirmation_required"
    err = await draft(api, t, uid, keys=["BCS-FA26-1A"], expect=422)  # not offered: never built
    assert err["code"] == "invalid_choice"
    err = await draft(api, t, uid, keys=["BCS-SP25-4A", "BCS-SP25-4B"], expect=422)
    assert err["code"] == "invalid_choice"
    d = await draft(api, t, uid, keys=["BCS-SP25-4B"])
    assert d["match"]["keys"] == ["BCS-SP25-4B"] and d["match"]["chosen_by_user"] is True


async def test_different_sections_and_batches_share_one_extraction(api, db):
    a = await student(api, program="BCS", batch="FA26", section="B")
    b = await student(api, program="BSE", batch="FA25", section=None)
    c = await student(api, program="BCS", batch="FA23", section="D")
    ua, ub, uc = await upload(api, a), await upload(api, b), await upload(api, c)
    da, db_, dc = await draft(api, a, ua), await draft(api, b, ub), await draft(api, c, uc)
    assert (da["match"]["keys"], db_["match"]["keys"], dc["match"]["keys"]) == (
        ["BCS-FA26-1B"], ["BSE-FA25-3"], ["BCS-FA23-7D"])
    assert {s["sections"][0] for s in sessions(da)} == {"BCS-FA26-1B"}
    assert {s["sections"][0] for s in sessions(db_)} == {"BSE-FA25-3"}
    ext = {(await db[C.UPLOADS].find_one({"_id": u}))["extraction_id"] for u in (ua, ub, uc)}
    assert len(ext) == 1 and await db[C.EXTRACTED_TIMETABLES].count_documents({}) == 1


async def test_no_match_gives_a_useful_message(api):
    t = await student(api, program="BCS", batch="FA20", section="A")
    uid = await upload(api, t)
    m = await match(api, t, uid)
    assert m["status"] == "not_found" and "FA20" in m["message"] and "profile" in m["message"]
    err = await draft(api, t, uid, expect=422)
    assert err["code"] == "no_match" and "FA20" in err["message"]
    t2 = await teacher(api, "John Smith")
    u2 = await upload(api, t2)
    m = await match(api, t2, u2)
    assert m["status"] == "not_found" and not m["candidates"]


async def test_cross_user_isolation(api, db):
    a = await student(api, program="BCS", batch="FA26", section="A")
    b = await student(api, program="BCS", batch="FA26", section="A")
    ua, ub = await upload(api, a, PAGE1), await upload(api, b, PAGE1)
    tb = await draft(api, b, ub)
    assert (await api.post(f"/timetables/{tb['id']}/confirm", headers=bearer(b))).status_code == 200
    before_b = [d async for d in db[C.USER_TIMETABLES].find({"user_id": b["user"]["id"]})]
    ta = await draft(api, a, ua)
    sid = sessions(ta)[0]["id"]
    for method, path, body in [("GET", f"/timetables/{ta['id']}", None),
                               ("PATCH", f"/timetables/{ta['id']}/sessions/{sid}", {"room": "HACK"}),
                               ("POST", f"/timetables/{ta['id']}/confirm", None),
                               ("POST", f"/timetables/{ta['id']}/cancel", None)]:
        r = await api.request(method, path, headers=bearer(b), json=body)
        assert r.status_code == 404, (method, path, r.status_code)
    assert (await api.get("/timetables/match", params={"upload_id": ua}, headers=bearer(b))).status_code == 404
    err = await draft(api, b, ua, expect=404)  # B cannot build from A's upload
    assert err["code"] in ("not_found", "upload_not_found")
    assert (await api.get(f"/timetables/{ta['id']}")).status_code == 401
    # A edits and confirms: B's records are byte-for-byte unchanged, A's draft is untouched by B's attempts
    await api.patch(f"/timetables/{ta['id']}/sessions/{sid}", headers=bearer(a), json={"room": "A-ROOM"})
    assert (await api.post(f"/timetables/{ta['id']}/confirm", headers=bearer(a))).status_code == 200
    after_b = [d async for d in db[C.USER_TIMETABLES].find({"user_id": b["user"]["id"]})]
    assert before_b == after_b
    act_a = (await api.get("/timetables/active", headers=bearer(a))).json()["data"]
    act_b = (await api.get("/timetables/active", headers=bearer(b))).json()["data"]
    assert act_a["id"] == ta["id"] and act_b["id"] == tb["id"]
    assert "HACK" not in str(act_a) and "A-ROOM" not in str(act_b)
    lst = (await api.get("/timetables", headers=bearer(b))).json()["data"]
    assert {x["id"] for x in lst["items"]} == {tb["id"]}


async def test_active_timetable_changes_only_on_confirmation(api, db):
    from . import versions_docs as vd

    t = await student(api, program="BCS", batch="FA26", section="A")
    r = await api.post("/uploads", headers=bearer(t), files={"file": ("v3.xlsx", vd.v3_bytes())})
    await settle(api)
    t1 = await draft(api, t, r.json()["data"]["id"])
    await api.post(f"/timetables/{t1['id']}/confirm", headers=bearer(t))
    u2 = await upload(api, t)  # the full V-4 document: a newer version
    t2 = await draft(api, t, u2)
    assert (await api.get("/timetables/active", headers=bearer(t))).json()["data"]["id"] == t1["id"]
    r = await api.post(f"/timetables/{t2['id']}/cancel", headers=bearer(t))
    assert r.json()["data"]["status"] == "cancelled"
    assert (await api.get("/timetables/active", headers=bearer(t))).json()["data"]["id"] == t1["id"]
    assert (await api.post(f"/timetables/{t2['id']}/confirm", headers=bearer(t))).status_code == 409
    t3 = await draft(api, t, u2)
    t4 = await draft(api, t, u2)  # a newer draft replaces the one under review
    assert (await api.get(f"/timetables/{t3['id']}", headers=bearer(t))).json()["data"]["status"] == "cancelled"
    await api.post(f"/timetables/{t4['id']}/confirm", headers=bearer(t))
    statuses = {d["_id"]: d["status"] async for d in db[C.USER_TIMETABLES].find({"user_id": t["user"]["id"]})}
    # Phase 07: a replaced timetable is "archived" (Phase 06 called it "superseded")
    assert statuses == {t1["id"]: "archived", t2["id"]: "cancelled", t3["id"]: "cancelled", t4["id"]: "active"}
    assert list(statuses.values()).count("active") == 1


async def test_one_active_per_user_is_enforced_by_the_database(api, db):
    from pymongo.errors import DuplicateKeyError
    t = await student(api)
    u = await upload(api, t, PAGE1)
    d = await draft(api, t, u)
    await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    raw = await db[C.USER_TIMETABLES].find_one({"_id": d["id"]})
    raw["_id"] = "x" * 32
    with pytest.raises(DuplicateKeyError):
        await db[C.USER_TIMETABLES].insert_one(raw)


async def test_confirm_rechecks_the_upload_gate(api, db):
    t = await student(api)
    u = await upload(api, t, PAGE1)
    d = await draft(api, t, u)
    await db[C.UPLOADS].update_one({"_id": u}, {"$set": {"extraction.validation_passed": False}})
    r = await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_activatable"
    assert (await api.get("/timetables/active", headers=bearer(t))).status_code == 404


async def test_faculty_exact_match_with_consolidated_labs_and_alias(api, db):
    t = await teacher(api, "Rab Nawaz")
    u = await upload(api, t)
    m = await match(api, t, u)
    assert (m["kind"], m["status"], m["method"]) == ("faculty", "matched", "exact")
    d = await draft(api, t, u)
    ss = sessions(d)
    assert ss and all(s["faculty"] == "Dr. Rab Nawaz" for s in ss)
    labs = [s for s in ss if s["class_type"] == "laboratory"]
    assert labs and all(s["consolidated"] and len(s["slot_indices"]) == 2 for s in labs)
    for day in d["week"]:  # never two back-to-back sessions that are one lab
        for x, y in zip(day["sessions"], day["sessions"][1:]):
            if x["class_type"] == "laboratory" and x["end"] == y["start"]:
                assert (x["subject"], x["room"], x["sections"]) != (y["subject"], y["room"], y["sections"])
    await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    aliases = (await api.get("/timetables/aliases", headers=bearer(t))).json()["data"]
    assert [a["alias_key"] for a in aliases] == ["rab nawaz|CS"]


async def test_faculty_ambiguous_name_needs_confirmation_then_alias(api):
    t = await teacher(api, "Muhammad Amjad", department="Computer Science")
    u = await upload(api, t)
    m = await match(api, t, u)
    assert m["status"] == "needs_confirmation" and m["multiple"] is True
    keys = {c["key"] for c in m["candidates"]}
    assert keys == {"muhammad amjad|ES", "muhammad amjad|MATH"}
    assert (await draft(api, t, u, expect=409))["code"] == "confirmation_required"
    d = await draft(api, t, u, keys=["muhammad amjad|MATH"])
    assert d["match"]["labels"] == ["Dr. Muhammad Amjad (MATH)"]
    assert all(s["faculty_department"] == "MATH" for s in sessions(d))
    await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    m2 = await match(api, t, u)
    assert (m2["status"], m2["method"], m2["selected"]) == ("matched", "alias", "muhammad amjad|MATH")
    aliases = (await api.get("/timetables/aliases", headers=bearer(t))).json()["data"]
    r = await api.delete(f"/timetables/aliases/{aliases[0]['id']}", headers=bearer(t))
    assert r.status_code == 200 and (await match(api, t, u))["status"] == "needs_confirmation"


async def test_faculty_spelling_variant_is_offered_not_chosen(api):
    t = await teacher(api, "Dr. Rab Nawaaz")
    u = await upload(api, t)
    m = await match(api, t, u)
    assert m["status"] == "needs_confirmation" and m["candidates"][0]["label"] == "Dr. Rab Nawaz (CS)"
    assert m["candidates"][0]["spellings"] == ["Dr.Rab Nawaz(CS)"]
    d = await draft(api, t, u, keys=[m["candidates"][0]["key"]])
    assert d["session_count"] > 0


async def test_account_deletion_removes_personal_timetables_and_aliases(api, db):
    t = await teacher(api, "Rab Nawaz")
    u = await upload(api, t)
    d = await draft(api, t, u)
    await api.post(f"/timetables/{d['id']}/confirm", headers=bearer(t))
    uid = t["user"]["id"]
    assert await db[C.USER_TIMETABLES].count_documents({"user_id": uid}) == 1
    r = await api.request("DELETE", "/users/me", headers=bearer(t), json={"password": PASSWORD})
    assert r.status_code == 200
    assert await db[C.USER_TIMETABLES].count_documents({"user_id": uid}) == 0
    assert await db[C.FACULTY_ALIASES].count_documents({"user_id": uid}) == 0
