"""Fixtures for Phase 02: the full API on a fresh database of the REAL MongoDB (TEST_MONGODB_URI)."""
from __future__ import annotations

import itertools
import uuid

import pytest
import pytest_asyncio

from app.core import clock, ratelimit
from app.core.email import MEMORY_OUTBOX
from database import mongo

from ..conftest import TEST_MONGODB_URI, make_settings, running_app

PASSWORD = "Timetable2026"
_n = itertools.count(1)


@pytest_asyncio.fixture
async def api():
    if not TEST_MONGODB_URI:
        pytest.skip("set TEST_MONGODB_URI to a real MongoDB / Atlas")
    name = f"sta_p02_{uuid.uuid4().hex[:10]}"
    MEMORY_OUTBOX.clear()
    clock.reset()
    ratelimit.reset_memory()
    s = make_settings(mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True, mongodb_timeout_ms=5000)
    async with running_app(s) as (app, c):
        c.app = app
        yield c
        await mongo.client.drop_database(name)
    clock.reset()


@pytest.fixture
def db():
    return mongo.get_db()


def student_body(**over) -> dict:
    n = next(_n)
    b = {"full_name": f"Student Number{n}", "registration_number": f"SP25-BCS-{n:03d}", "email": f"s{n}@cuivehari.edu.pk",
         "username": f"student{n}", "department": "Computer Science", "program": "BCS", "batch": "SP25", "section": "A",
         "password": PASSWORD, "confirm_password": PASSWORD, "accept_terms": True}
    b.update(over)
    return b


def faculty_body(**over) -> dict:
    n = next(_n)
    b = {"full_name": f"Faculty Member{n}", "employee_id": f"CUI-EMP-{n:04d}", "department": "Computer Science",
         "email": f"f{n}@cuivehari.edu.pk", "username": f"faculty{n}", "password": PASSWORD, "confirm_password": PASSWORD}
    b.update(over)
    return b


def last_code(email: str, kind: str) -> str:
    return [m for m in MEMORY_OUTBOX if m["to"] == email.lower() and m["kind"] == kind][-1]["code"]


async def register(api, role: str = "student", verify: bool = True, **over) -> dict:
    body = student_body(**over) if role == "student" else faculty_body(**over)
    r = await api.post(f"/auth/register/{role}", json=body)
    assert r.status_code == 201, r.text
    if verify:
        r2 = await api.post("/auth/verify-email", json={"email": body["email"], "code": last_code(body["email"], "verify")})
        assert r2.status_code == 200, r2.text
    return body


async def login(api, body: dict, remember: bool = True) -> dict:
    r = await api.post("/auth/login", json={"login": body["username"], "password": body.get("new_password", PASSWORD),
                                            "remember_me": remember})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}
