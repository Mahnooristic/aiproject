"""Uploads whose job was lost, or that an older checker refused, must not be a dead end for the user."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.core import clock
from database import C

from ..auth.conftest import bearer, login, register
from .conftest import settle
from .test_extraction_api import DATASETS

pytestmark = pytest.mark.mongodb
PDF = (DATASETS / "positive/comsats_bcs_fa26_1a_page.pdf").read_bytes()


async def user(api):
    return await login(api, await register(api, "student", verify=True))


async def send(api, t, data=PDF, name="timetable.pdf"):
    r = await api.post("/uploads", headers=bearer(t), files={"file": (name, data, "application/pdf")})
    assert r.status_code in (200, 201), r.text
    return r.json()["data"]


async def status(api, t, upload_id):
    return (await api.get(f"/uploads/{upload_id}", headers=bearer(t))).json()["data"]["status"]


@pytest.mark.parametrize("stage,field", [("validating", "validation_started_at"), ("processing", "extraction_started_at")])
async def test_job_lost_in_a_restart_is_resumed_while_the_app_polls(api, db, stage, field):
    t = await user(api)
    up = await send(api, t)
    await settle(api)
    recent, old = clock.utcnow(), clock.utcnow() - timedelta(hours=2)
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {"status": stage, field: recent}})
    assert await status(api, t, up["id"]) == stage  # still within its time: left alone
    await settle(api)
    assert await status(api, t, up["id"]) == stage
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": {field: old}})
    assert await status(api, t, up["id"]) == "validating"
    await settle(api)
    assert await status(api, t, up["id"]) == "extracted"


async def test_unreachable_queue_does_not_strand_the_upload(api):
    s = api.app.state.validation.s
    before = (s.celery_enabled, s.redis_url)
    s.celery_enabled, s.redis_url = True, "redis://127.0.0.1:1/0"
    try:
        t = await user(api)
        up = await send(api, t)
        await settle(api)
        assert await status(api, t, up["id"]) == "extracted"
    finally:
        s.celery_enabled, s.redis_url = before


async def test_file_refused_by_an_older_checker_is_checked_again_when_shared_again(api, db):
    t = await user(api)
    up = await send(api, t)
    await settle(api)
    refused = {"status": "invalid", "validation.decision": "invalid", "validation.engine_version": "classifier-1.0"}
    await db[C.UPLOADS].update_one({"_id": up["id"]}, {"$set": refused})
    again = await send(api, t)
    assert again["id"] == up["id"] and again["duplicate"] is True
    await settle(api)
    assert await status(api, t, up["id"]) == "extracted"


async def test_pdf_with_bytes_after_the_end_marker_is_accepted_and_read(api):
    t = await user(api)
    up = await send(api, t, PDF + bytes(5000), "Timetable V-4. Fall 2026")
    assert up["original_filename"].endswith(".pdf")
    await settle(api)
    assert await status(api, t, up["id"]) == "extracted"
