"""Phase 04: document validation through the API, against the REAL MongoDB (and a real Celery worker)."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from bson import json_util

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from app.core import clock
from app.main import create_app
from app.modules.uploads import storage
from app.modules.uploads.models import UploadDoc
from app.modules.uploads.processing import ensure_activatable
from app.modules.uploads.schemas import INVALID_MESSAGE, INVALID_TITLE
from database import C, mongo

from ..auth.conftest import bearer, login, register, student_body
from ..conftest import TEST_MONGODB_URI, make_settings
from .conftest import settle

pytestmark = pytest.mark.mongodb
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
ROOT = Path(__file__).resolve().parents[2]


async def user(api, role="student"):
    return await login(api, await register(api, role))


async def share(api, t, rel: str):
    p = DATASETS / rel
    return await api.post("/uploads", headers=bearer(t), files={"file": (p.name, p.read_bytes())})


async def get(api, t, uid):
    return (await api.get(f"/uploads/{uid}", headers=bearer(t))).json()["data"]


async def test_valid_timetable_with_live_progress(api, db):
    t = await user(api)
    up = (await share(api, t, "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf")).json()["data"]
    assert up["status"] == "validating" and up["validation_progress"]["total"] == 10 and up["activatable"] is False
    seen = []
    for _ in range(4000):
        cur = await get(api, t, up["id"])
        if cur["status"] != "validating":
            break
        if cur["validation_progress"]:
            seen.append(cur["validation_progress"]["step"])
        await asyncio.sleep(0.002)
    await settle(api)
    assert seen == sorted(seen) and max(seen, default=0) >= 1  # progress only moves forward
    cur = await get(api, t, up["id"])
    v = cur["validation"]
    # Phase 05: the same job goes on to extract the timetable (validated -> processing -> extracted)
    assert cur["status"] == "extracted" and cur["activatable"] is True and cur["validation_progress"] is None
    assert cur["extraction"]["sections"] == 80 and cur["extraction"]["lectures"] == 856
    assert v["decision"] == "valid" and v["confidence"] == 1.0 and v["title"] == "Timetable verified"
    assert (v["semester"], v["version_label"], v["document_date"]) == ("Fall 2026", "V-4", "2026-10-05")
    assert v["section_count"] == 79 and len(v["sections"]) == 50 and v["institution"] == "COMSATS University Islamabad"
    assert [s["key"] for s in v["steps"]] == ["mime", "integrity", "text", "tables", "classification", "indicators",
                                              "semester_version", "batch_section", "confidence", "decision"]
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    assert raw["validation"]["decision"] == "valid" and raw["validation_attempts"] == 1
    assert raw["validation_finished_at"] >= raw["validation_started_at"]


@pytest.mark.parametrize("rel,doc_type", [
    ("negative/fee_challan_fall2026.pdf", "fee_challan"), ("negative/assignment_programming_fundamentals.pdf", "assignment"),
    ("negative/invoice_stationery.pdf", "invoice"), ("negative/book_introduction_to_algorithms.pdf", "book"),
    ("negative/sales_report.xlsx", "general_spreadsheet"), ("negative/contacts.csv", "general_spreadsheet"),
    ("negative/random_landscape_photo.jpg", "image_without_text"), ("negative/result_card_spring2026.pdf", "result_card"),
])
async def test_unrelated_documents_are_invalid_with_the_required_message(api, rel, doc_type):
    t = await user(api)
    up = (await share(api, t, rel)).json()["data"]
    await settle(api)
    cur = await get(api, t, up["id"])
    v = cur["validation"]
    assert cur["status"] == "invalid" and cur["activatable"] is False
    assert v["title"] == INVALID_TITLE == "Invalid Timetable File"
    assert v["message"] == INVALID_MESSAGE == ("This file cannot be used to generate your timetable. "
                                               "Please share your official university timetable.")
    assert v["reason"] and v["document_type"] == doc_type


@pytest.mark.parametrize("rel", ["ambiguous/office_meeting_schedule.xlsx", "ambiguous/university_bus_timetable.pdf",
                                 "ambiguous/blank_timetable_template.csv"])
async def test_uncertain_documents_need_review_and_are_never_activatable(api, rel):
    t = await user(api)
    up = (await share(api, t, rel)).json()["data"]
    await settle(api)
    cur = await get(api, t, up["id"])
    assert cur["status"] == "needs_review" and cur["activatable"] is False
    assert cur["validation"]["decision"] == "uncertain" and cur["validation"]["reason"]
    raw = UploadDoc.from_mongo(await mongo.get_db()[C.UPLOADS].find_one({"_id": up["id"]}))
    with pytest.raises(Exception) as e:
        ensure_activatable(raw)
    assert getattr(e.value, "code", None) == "not_activatable"


def _snapshot(db_sync, exclude_upload_ids: set[str]) -> dict:
    """Every document of every collection, except the uploads under test (and their GridFS content)."""
    out = {}
    excluded_files = {f["_id"] for f in db_sync[storage.FILES].find({"metadata.upload_id": {"$in": list(exclude_upload_ids)}})}
    for name in sorted(db_sync.list_collection_names()):
        if name.startswith("system."):
            continue
        docs = []
        for d in db_sync[name].find().sort("_id", 1):
            if name == C.UPLOADS and d["_id"] in exclude_upload_ids:
                continue
            if name == C.TIMETABLE_VERSIONS and d.get("upload_id") in exclude_upload_ids:
                continue  # Phase 07: the registry records the uploads under test themselves (e.g. "invalid")
            if name == storage.FILES and d["_id"] in excluded_files or name == storage.CHUNKS and d["files_id"] in excluded_files:
                continue
            docs.append(d)
        out[name] = json_util.dumps(docs, sort_keys=True)
    return out


async def test_invalid_or_uncertain_document_changes_nothing_else(api, db):
    """Critical safety: an existing active timetable, its versions, reminders and another user's data stay exactly
    as they were. (The timetable collections are filled as the timetable phase will; validation must not care.)"""
    a, b = await user(api), await user(api, "faculty")
    a_id, b_id = a["user"]["id"], b["user"]["id"]
    now = clock.utcnow()
    for owner in (a_id, b_id):
        await db["timetables"].insert_one({"_id": f"tt-{owner}", "user_id": owner, "status": "active", "semester": "Fall 2026",
                                           "version_label": "V-3", "activated_at": now})
        # Phase 07 collections, filled with valid records of an earlier V-2 -> V-3 history
        await db["timetable_versions"].insert_many([
            {"_id": f"v{n}-{owner}", "user_id": owner, "upload_id": f"up{n}-{owner}", "filename": f"tt_v{n}.pdf",
             "sha256": str(n) * 64, "validation_status": "extracted", "version_label": f"V-{n}",
             "decision": "archived" if n == 2 else "activated", "created_at": now} for n in (2, 3)])
        await db["reminders"].insert_many([
            {"_id": f"r{i}-{owner}", "user_id": owner, "timetable_id": f"tt-{owner}", "session_id": f"s{i}",
             "day": "Monday", "remind_at": "08:00", "status": "scheduled",
             "next_fire_at": now + timedelta(days=1, minutes=i)} for i in range(3)])
    b_upload = (await share(api, b, "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf")).json()["data"]
    await settle(api)
    import pymongo

    sync = pymongo.MongoClient(TEST_MONGODB_URI)[db.name]
    before = _snapshot(sync, set())
    new_ids = set()
    for rel in ("negative/fee_challan_fall2026.pdf", "ambiguous/office_meeting_schedule.xlsx",
                "negative/random_shapes.png", "negative/stock_prices.csv"):
        new_ids.add((await share(api, a, rel)).json()["data"]["id"])
    await settle(api)
    # retrying and cancelling them changes nothing else either
    first = sorted(new_ids)[0]
    await api.post(f"/uploads/{first}/validate", headers=bearer(a))
    await settle(api)
    await api.post(f"/uploads/{first}/cancel", headers=bearer(a))
    after = _snapshot(sync, new_ids)
    assert before == after
    statuses = {d["status"] for d in sync[C.UPLOADS].find({"_id": {"$in": list(new_ids)}})}
    assert statuses <= {"invalid", "needs_review", "cancelled"}
    assert (await get(api, b, b_upload["id"]))["status"] == "extracted"
    sync.client.close()


async def test_retry_rules(api, db):
    t, other = await user(api), await user(api)
    inv = (await share(api, t, "negative/invoice_stationery.pdf")).json()["data"]
    ok_ = (await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")).json()["data"]
    await settle(api)
    r = await api.post(f"/uploads/{inv['id']}/validate", headers=bearer(t))  # retry an invalid result
    assert r.status_code == 200 and r.json()["data"]["status"] == "validating"
    await settle(api)
    cur = await get(api, t, inv["id"])
    assert cur["status"] == "invalid" and cur["validation_attempts"] == 2  # deterministic: same verdict
    r = await api.post(f"/uploads/{ok_['id']}/validate", headers=bearer(t))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_revalidatable"  # already validated
    assert (await api.post(f"/uploads/{inv['id']}/validate", headers=bearer(other))).status_code == 404
    await api.post(f"/uploads/{inv['id']}/cancel", headers=bearer(t))
    assert (await api.post(f"/uploads/{inv['id']}/validate", headers=bearer(t))).status_code == 409  # cancelled


async def test_server_side_failure_is_failed_not_invalid_and_retryable(api, db):
    t = await user(api)
    up = (await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")).json()["data"]
    await settle(api)
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    # storage loss: the GridFS chunks disappear (a real failure of the storage layer, not a mocked one)
    await db[storage.CHUNKS].delete_many({"files_id": raw["gridfs_id"]})
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {"status": "failed"}})
    r = await api.post(f"/uploads/{up['id']}/validate", headers=bearer(t))
    assert r.status_code == 200
    await settle(api)
    cur = await get(api, t, up["id"])
    assert cur["status"] == "failed" and cur["validation"] is None and cur["activatable"] is False
    assert "Please try again" in cur["validation_error"]
    assert (await api.post(f"/uploads/{up['id']}/validate", headers=bearer(t))).status_code == 200  # still retryable
    await settle(api)


async def test_cancel_during_validation_discards_the_late_result(api, db):
    t = await user(api)
    up = (await share(api, t, "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf")).json()["data"]
    r = await api.post(f"/uploads/{up['id']}/cancel", headers=bearer(t))  # while it is validating
    assert r.status_code == 200
    await settle(api)
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    assert raw["status"] == "cancelled" and raw["validation"] is None and raw["gridfs_id"] is None


async def test_abandoned_validation_is_reclaimed_but_a_running_one_is_not(api, db):
    t = await user(api)
    up = (await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")).json()["data"]
    await settle(api)
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {"status": "validating", "validation": None,
                                                                "validation_started_at": clock.utcnow()}})
    assert (await api.post(f"/uploads/{up['id']}/validate", headers=bearer(t))).status_code == 409  # still running
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {
        "validation_started_at": clock.utcnow() - timedelta(minutes=11)}})  # the worker died 11 minutes ago
    assert (await api.post(f"/uploads/{up['id']}/validate", headers=bearer(t))).status_code == 200
    await settle(api)
    assert (await get(api, t, up["id"]))["status"] == "extracted"


async def test_duplicate_of_a_checked_file_returns_its_result_without_rechecking(api, db):
    t = await user(api)
    first = (await share(api, t, "negative/fee_challan_fall2026.pdf")).json()["data"]
    await settle(api)
    again = await share(api, t, "negative/fee_challan_fall2026.pdf")
    assert again.status_code == 200
    d = again.json()["data"]
    assert d["duplicate"] and d["id"] == first["id"] and d["status"] == "invalid" and d["validation_attempts"] == 1
    assert d["validation"]["title"] == INVALID_TITLE


async def test_activation_gate():
    def doc(status, decision):
        now = clock.utcnow()
        return UploadDoc(user_id="u", role="student", original_filename="t.pdf", file_type="pdf",
                         mime_type="application/pdf", size_bytes=1, sha256="0" * 64, status=status,
                         status_updated_at=now, created_at=now, updated_at=now,
                         validation={"decision": decision, "reason": "r"} if decision else None)
    ensure_activatable(doc("validated", "valid"))
    for status, decision in [("needs_review", "uncertain"), ("invalid", "invalid"), ("failed", None),
                             ("received", None), ("validating", None), ("validated", "uncertain"), ("cancelled", "valid")]:
        with pytest.raises(Exception) as e:
            ensure_activatable(doc(status, decision))
        assert e.value.code == "not_activatable" and e.value.status_code == 409


async def test_image_without_ocr_needs_review(api):
    api.app.state.settings.ocr_enabled = False
    try:
        t = await user(api)
        up = (await share(api, t, "positive/comsats_page_screenshot.png")).json()["data"]
        await settle(api)
        cur = await get(api, t, up["id"])
        assert cur["status"] == "needs_review" and not cur["activatable"]
        assert "Text recognition is not available" in cur["validation"]["reason"]
    finally:
        api.app.state.settings.ocr_enabled = True


async def test_list_shows_validation_status(api):
    t = await user(api)
    await share(api, t, "negative/contacts.csv")
    await settle(api)
    items = (await api.get("/uploads", headers=bearer(t))).json()["data"]["items"]
    assert items[0]["status"] == "invalid" and items[0]["validation"]["title"] == INVALID_TITLE


@pytest.mark.redis
def test_validation_on_a_real_celery_worker():
    """CELERY_ENABLED: the API only claims; a separate worker process runs the pipeline and stores the result."""
    if not (TEST_MONGODB_URI and TEST_REDIS_URL):
        pytest.skip("set TEST_MONGODB_URI and TEST_REDIS_URL")
    name = f"sta_p04_{uuid.uuid4().hex[:10]}"
    env = {**os.environ, "REDIS_URL": TEST_REDIS_URL, "APP_ENV": "test", "MONGODB_URI": TEST_MONGODB_URI,
           "MONGODB_DB": name, "JWT_SECRET": make_settings().jwt_secret, "CELERY_ENABLED": "true",
           "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'backend'}"}
    worker = subprocess.Popen(
        [sys.executable, "-m", "celery", "-A", "app.workers.celery_app", "worker", "--pool=solo", "--loglevel=info",
         "-Q", "celery", "-n", f"p04-{uuid.uuid4().hex[:6]}@%h"],
        cwd=ROOT / "backend", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    async def scenario():
        s = make_settings(mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True,
                          redis_url=TEST_REDIS_URL, celery_enabled=True)
        app = create_app(s)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                body = student_body()
                await c.post("/auth/register/student", json=body)
                from app.core.email import MEMORY_OUTBOX
                code = next(m["code"] for m in reversed(MEMORY_OUTBOX) if m["to"] == body["email"])
                await c.post("/auth/verify-email", json={"email": body["email"], "code": code})
                tok = (await c.post("/auth/login", json={"login": body["username"], "password": body["password"]})).json()["data"]
                p = DATASETS / "negative/fee_challan_fall2026.pdf"
                up = (await c.post("/uploads", headers=bearer(tok), files={"file": (p.name, p.read_bytes())})).json()["data"]
                assert up["status"] == "validating"
                assert not app.state.validation._tasks  # nothing runs in the API process
                for _ in range(300):
                    cur = (await c.get(f"/uploads/{up['id']}", headers=bearer(tok))).json()["data"]
                    if cur["status"] != "validating":
                        return cur
                    await asyncio.sleep(0.2)
                raise AssertionError("worker did not finish")

    cur = None
    try:
        cur = asyncio.run(scenario())
    finally:
        worker.terminate()
        try:
            out, _ = worker.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
            out = ""
        import pymongo

        pymongo.MongoClient(TEST_MONGODB_URI).drop_database(name)
        time.sleep(0.2)
    assert cur is not None, out[-3000:]
    assert cur["status"] == "invalid" and cur["validation"]["document_type"] == "fee_challan", cur
    assert "uploads.validate" in out, out[-3000:]
