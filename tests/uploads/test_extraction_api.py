"""Phase 05: extraction as a background job through the API, against the REAL MongoDB (and a real Celery worker)."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

from ai_engine.datasets.build_datasets import ROOT as DATASETS
from ai_engine.extraction import ENGINE_VERSION, ExtractionFailed
from app.core import clock
from app.main import create_app
from app.modules.uploads import processing
from app.modules.uploads.models import UploadDoc
from app.modules.uploads.processing import ensure_activatable, is_activatable
from database import C

from ..auth.conftest import PASSWORD, bearer, login, register, student_body
from ..conftest import TEST_MONGODB_URI, make_settings
from .conftest import settle

pytestmark = pytest.mark.mongodb
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
ROOT = Path(__file__).resolve().parents[2]
FULL = "CUI_Central_Timetable_Undergraduate_RV-4_Fall-2026.pdf"


async def user(api):
    return await login(api, await register(api, "student"))


async def share(api, t, rel):
    p = DATASETS / rel
    return (await api.post("/uploads", headers=bearer(t), files={"file": (p.name, p.read_bytes())})).json()["data"]


async def get(api, t, uid):
    return (await api.get(f"/uploads/{uid}", headers=bearer(t))).json()["data"]


async def test_valid_pdf_is_extracted_in_the_background_with_progress(api, db):
    t = await user(api)
    up = await share(api, t, FULL)
    assert up["status"] == "validating" and up["extraction"] is None  # the request did not wait for anything
    seen_status, steps = [], []
    for _ in range(20000):
        cur = await get(api, t, up["id"])
        if not seen_status or seen_status[-1] != cur["status"]:
            seen_status.append(cur["status"])
        if cur["status"] == "processing" and cur["extraction_progress"]:
            steps.append(cur["extraction_progress"]["step"])
            assert cur["extraction_progress"]["total"] == 14
        if cur["status"] in ("extracted", "failed"):
            break
        await asyncio.sleep(0.001)
    await settle(api)
    assert seen_status[0] == "validating" and seen_status[-1] == "extracted"
    assert "processing" in seen_status
    assert steps == sorted(steps)
    cur = await get(api, t, up["id"])
    e = cur["extraction"]
    assert (e["sections"], e["lectures"], e["labs"], e["labs_consolidated"]) == (80, 856, 178, 152)
    assert e["validation_passed"] and e["validation_errors"] == 0 and e["pages_ocr"] == 0
    assert (e["semester"], e["version_label"], e["version_number"]) == ("Fall 2026", "V-4", 4)
    assert e["engine_version"] == ENGINE_VERSION and e["reused"] is False
    assert cur["activatable"] and cur["extraction_progress"] is None and cur["validation"]["decision"] == "valid"
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    assert raw["extraction_id"] == f"{raw['sha256']}:{ENGINE_VERSION}"
    stored = await db[C.EXTRACTED_TIMETABLES].find_one({"_id": raw["extraction_id"]})
    assert len(stored["result"]["sections"]) == 80 and "user_id" not in stored  # no user data in the shared result


async def test_preview_all_sections_and_one_section(api):
    t = await user(api)
    up = await share(api, t, FULL)
    await settle(api)
    r = await api.get(f"/uploads/{up['id']}/preview", headers=bearer(t))
    assert r.status_code == 200
    p = r.json()["data"]
    assert len(p["sections"]) == 80 and p["section"] is None
    assert [s["start"] for s in p["slots"] if not s["is_break"]] == ["08:30", "10:00", "11:30", "13:30", "15:00", "16:30"]
    r = await api.get(f"/uploads/{up['id']}/preview", params={"section": "BCS-FA26-1A"}, headers=bearer(t))
    sec = r.json()["data"]["section"]
    assert sec["section_id"] == "BCS-FA26-1A" and len(sec["items"]) == 12 and sec["home_rooms"]
    lab = [x for x in sec["items"] if x["day"] == "Friday" and x["class_type"] == "laboratory"]
    assert len(lab) == 1 and (lab[0]["start"], lab[0]["end"], lab[0]["room"]) == ("13:30", "16:30", "CS LAB-2")
    assert lab[0]["merge_evidence"] == "merged_cell" and lab[0]["slot_indices"] == [4, 5]
    r = await api.get(f"/uploads/{up['id']}/preview", params={"section": "XYZ-FA26-9"}, headers=bearer(t))
    assert r.status_code == 404


async def test_single_section_file_preview_selects_it(api):
    t = await user(api)
    up = await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")
    await settle(api)
    p = (await api.get(f"/uploads/{up['id']}/preview", headers=bearer(t))).json()["data"]
    assert p["section"]["section_id"] == "BCS-FA26-1A" and len(p["section"]["items"]) == 12


async def test_preview_is_owner_only_and_needs_an_extracted_upload(api):
    a, b = await user(api), await user(api)
    up = await share(api, a, "positive/comsats_bcs_fa26_1a_page.pdf")
    bad = await share(api, a, "negative/invoice_stationery.pdf")
    await settle(api)
    assert (await api.get(f"/uploads/{up['id']}/preview", headers=bearer(b))).status_code == 404
    assert (await api.get(f"/uploads/{up['id']}/preview")).status_code == 401
    r = await api.get(f"/uploads/{bad['id']}/preview", headers=bearer(a))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_extracted"
    assert (await get(api, a, bad["id"]))["status"] == "invalid"  # an invalid file is never extracted


async def test_same_file_from_two_users_is_extracted_once_and_released_with_the_last_account(api, db):
    a, b = await user(api), await user(api)
    ua = await share(api, a, "positive/comsats_bse_section_pages.pdf")
    await settle(api)
    ub = await share(api, b, "positive/comsats_bse_section_pages.pdf")
    await settle(api)
    ea, eb = (await get(api, a, ua["id"]))["extraction"], (await get(api, b, ub["id"]))["extraction"]
    assert ea["reused"] is False and eb["reused"] is True and ea["lectures"] == eb["lectures"]
    raw_a = await db[C.UPLOADS].find_one({"_id": ua["id"]})
    raw_b = await db[C.UPLOADS].find_one({"_id": ub["id"]})
    assert raw_a["extraction_id"] == raw_b["extraction_id"]
    assert await db[C.EXTRACTED_TIMETABLES].count_documents({"_id": raw_a["extraction_id"]}) == 1
    # A deletes the account: B still uses the result, so it stays
    r = await api.request("DELETE", "/users/me", headers=bearer(a), json={"password": PASSWORD})
    assert r.status_code == 200
    assert await db[C.EXTRACTED_TIMETABLES].count_documents({"_id": raw_a["extraction_id"]}) == 1
    assert (await api.get(f"/uploads/{ub['id']}/preview", headers=bearer(b))).status_code == 200
    # B deletes the account too: nothing derived from the file is kept
    r = await api.request("DELETE", "/users/me", headers=bearer(b), json={"password": PASSWORD})
    assert r.status_code == 200
    assert await db[C.EXTRACTED_TIMETABLES].count_documents({"_id": raw_a["extraction_id"]}) == 0


async def test_api_stays_responsive_while_extracting(api):
    t = await user(api)
    up = await share(api, t, FULL)
    slowest, busy = 0.0, 0
    for _ in range(400):
        t0 = time.perf_counter()
        cur = await get(api, t, up["id"])
        slowest = max(slowest, time.perf_counter() - t0)
        if cur["status"] in ("validating", "processing"):
            busy += 1
        else:
            break
        await asyncio.sleep(0.005)
    await settle(api)
    assert busy >= 3  # requests were answered while the job was running
    assert slowest < 0.5, slowest
    assert (await get(api, t, up["id"]))["status"] == "extracted"


async def test_extraction_failure_is_reported_and_retryable(api, monkeypatch):
    """The engine's own 'no grid' error (raised here on purpose) ends in failed / extraction, never extracted."""
    real = processing.ExtractionPipeline

    class Broken(real):
        def _layout(self):
            raise ExtractionFailed("No timetable grid (weekdays × time slots) could be found.")

    monkeypatch.setattr(processing, "ExtractionPipeline", Broken)
    t = await user(api)
    up = await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")
    await settle(api)
    cur = await get(api, t, up["id"])
    assert cur["status"] == "failed" and cur["failed_stage"] == "extraction" and not cur["activatable"]
    assert "grid could not be read" in cur["extraction_error"] and cur["validation"]["decision"] == "valid"
    monkeypatch.setattr(processing, "ExtractionPipeline", real)
    assert (await api.post(f"/uploads/{up['id']}/validate", headers=bearer(t))).status_code == 200
    await settle(api)
    cur = await get(api, t, up["id"])
    assert cur["status"] == "extracted" and cur["failed_stage"] is None and cur["extraction_error"] is None


async def test_cancel_between_stages_stores_nothing(api, db):
    t = await user(api)
    up = await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")
    await settle(api)
    raw = await db[C.UPLOADS].find_one({"_id": up["id"]})
    await db[C.EXTRACTED_TIMETABLES].delete_many({})
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {"status": "cancelled", "extraction_id": None}})
    doc = UploadDoc.from_mongo(raw)
    report = processing.ValidationReport.model_validate(raw["validation"])
    assert await processing.extract(api.app.state.settings, doc, b"", report) is None
    assert await db[C.EXTRACTED_TIMETABLES].count_documents({}) == 0
    assert (await db[C.UPLOADS].find_one({"_id": up["id"]}))["status"] == "cancelled"


async def test_extraction_can_be_switched_off(api):
    api.app.state.settings.extraction_enabled = False
    try:
        t = await user(api)
        up = await share(api, t, "positive/comsats_bcs_fa26_1a_page.pdf")
        await settle(api)
        cur = await get(api, t, up["id"])
        assert cur["status"] == "validated" and cur["activatable"] and cur["extraction"] is None
    finally:
        api.app.state.settings.extraction_enabled = True


async def test_activation_gate_after_extraction():
    def doc(status, decision, passed=None):
        now = clock.utcnow()
        return UploadDoc(user_id="u", role="student", original_filename="t.pdf", file_type="pdf",
                         mime_type="application/pdf", size_bytes=1, sha256="0" * 64, status=status,
                         status_updated_at=now, created_at=now, updated_at=now,
                         validation={"decision": decision} if decision else None,
                         extraction={"validation_passed": passed} if passed is not None else None)
    for ok in (doc("validated", "valid"), doc("processing", "valid"), doc("extracted", "valid", True)):
        ensure_activatable(ok)
        assert is_activatable(ok)
    for bad in (doc("extracted", "valid", False), doc("extracted", "uncertain", True), doc("processing", "invalid"),
                doc("failed", "valid"), doc("cancelled", "valid", True)):
        assert not is_activatable(bad)
        with pytest.raises(Exception) as e:
            ensure_activatable(bad)
        assert e.value.code == "not_activatable"


@pytest.mark.redis
def test_extraction_on_a_real_celery_worker():
    """CELERY_ENABLED: the worker process validates AND extracts; the API process runs nothing."""
    if not (TEST_MONGODB_URI and TEST_REDIS_URL):
        pytest.skip("set TEST_MONGODB_URI and TEST_REDIS_URL")
    name = f"sta_p05_{uuid.uuid4().hex[:10]}"
    env = {**os.environ, "REDIS_URL": TEST_REDIS_URL, "APP_ENV": "test", "MONGODB_URI": TEST_MONGODB_URI,
           "MONGODB_DB": name, "JWT_SECRET": make_settings().jwt_secret, "CELERY_ENABLED": "true",
           "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'backend'}"}
    worker = subprocess.Popen(
        [sys.executable, "-m", "celery", "-A", "app.workers.celery_app", "worker", "--pool=solo", "--loglevel=info",
         "-Q", "celery", "-n", f"p05-{uuid.uuid4().hex[:6]}@%h"],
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
                p = DATASETS / "positive/comsats_bcs_fa26_1a_page.pdf"
                up = (await c.post("/uploads", headers=bearer(tok), files={"file": (p.name, p.read_bytes())})).json()["data"]
                assert not app.state.validation._tasks
                for _ in range(300):
                    cur = (await c.get(f"/uploads/{up['id']}", headers=bearer(tok))).json()["data"]
                    if cur["status"] in ("extracted", "failed", "invalid", "needs_review"):
                        prev = (await c.get(f"/uploads/{up['id']}/preview", headers=bearer(tok))).json()["data"]
                        return cur, prev
                    await asyncio.sleep(0.2)
                raise AssertionError("worker did not finish")

    res = None
    try:
        res = asyncio.run(scenario())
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
    assert res is not None, out[-3000:]
    cur, prev = res
    assert cur["status"] == "extracted" and cur["extraction"]["lectures"] == 12, cur
    assert prev["section"]["section_id"] == "BCS-FA26-1A"
    assert "upload" in out and "extracted" in out, out[-3000:]
