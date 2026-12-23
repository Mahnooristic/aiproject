"""Phase 02 verification fixes: password policy context, email-outage robustness, role / verified
dependencies and Redis-backed rate limiting. Real MongoDB (and real Redis where marked)."""
from __future__ import annotations

import os
import random
import socket
import uuid

import httpx
import pytest
from fastapi import Depends

from app.core import ratelimit
from app.core.deps import CurrentUser, require_role, verified_user
from app.core.email import MEMORY_OUTBOX
from app.main import create_app
from database import C, mongo

from ..conftest import TEST_MONGODB_URI, make_settings
from .conftest import PASSWORD, bearer, last_code, login, register, student_body

TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
pytestmark = pytest.mark.mongodb


# ---------------------------------------------------------------- F2: policy knows whose password it is

async def test_change_password_rejects_username_and_email_name(api):
    s = await register(api, username="ayeshanoor", email="ayesha.k@cuivehari.edu.pk")
    t = await login(api, s)
    for new in ("Ayeshanoor2026", "xAYESHA.K2026"):
        r = await api.put("/users/me/password", headers=bearer(t),
                          json={"current_password": PASSWORD, "new_password": new, "confirm_password": new})
        assert r.status_code == 422, r.text
        assert r.json()["error"]["details"][0]["field"] == "new_password"
    # still the old password, still signed in
    assert (await api.get("/users/me", headers=bearer(t))).status_code == 200
    assert (await api.post("/auth/login", json={"login": s["username"], "password": PASSWORD})).status_code == 200


async def test_reset_password_rejects_username_without_burning_the_code(api, db):
    s = await register(api, username="hamzaali")
    await api.post("/auth/forgot-password", json={"email": s["email"]})
    code = last_code(s["email"], "reset")
    r = await api.post("/auth/reset-password", json={"email": s["email"], "code": code,
                                                     "new_password": "Hamzaali2026", "confirm_password": "Hamzaali2026"})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "new_password"
    doc = await db[C.PASSWORD_RESET_TOKENS].find_one({})
    assert doc is not None and doc["attempts"] == 0  # the policy failure did not consume an attempt
    r = await api.post("/auth/reset-password", json={"email": s["email"], "code": code,
                                                     "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    assert r.status_code == 200, r.text


async def test_reset_password_unknown_email_still_generic(api):
    r = await api.post("/auth/reset-password", json={"email": "ghost@cuivehari.edu.pk", "code": "123456",
                                                     "new_password": "Unrelated2026", "confirm_password": "Unrelated2026"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_code"


# ---------------------------------------------------------------- F4: a mail outage is not a 500

def _closed_port() -> int:
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        return sk.getsockname()[1]  # released on close: nothing listens there


async def test_smtp_outage_does_not_break_registration_or_leak():
    if not TEST_MONGODB_URI:
        pytest.skip("set TEST_MONGODB_URI to a real MongoDB / Atlas")
    name = f"sta_p02_{uuid.uuid4().hex[:10]}"
    s = make_settings(mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True, mongodb_timeout_ms=5000,
                      email_backend="smtp", smtp_host="127.0.0.1", smtp_port=_closed_port(), smtp_starttls=False)
    app = create_app(s)
    async with app.router.lifespan_context(app):
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                body = student_body()
                r = await c.post("/auth/register/student", json=body)
                assert r.status_code == 201, r.text  # the account exists; the user can resend later
                db = mongo.get_db()
                assert await db[C.USERS].count_documents({"email": body["email"]}) == 1
                assert await db[C.VERIFICATION_TOKENS].count_documents({}) == 1
                # forgot / resend answer identically for real and unknown addresses even when mail is down
                real = await c.post("/auth/forgot-password", json={"email": body["email"]})
                ghost = await c.post("/auth/forgot-password", json={"email": "ghost@cuivehari.edu.pk"})
                assert real.status_code == ghost.status_code == 200 and real.json()["data"] == ghost.json()["data"]
                r = await c.post("/auth/resend-verification", json={"email": body["email"]})
                assert r.status_code == 200
        finally:
            await mongo.client.drop_database(name)


# ---------------------------------------------------------------- F5: role and verified dependencies

async def test_require_role_and_verified_user_dependencies(api):
    app = api.app

    @app.get("/_t/faculty-only")
    async def faculty_only(u: CurrentUser = Depends(require_role("faculty"))):
        return {"id": u.id}

    @app.get("/_t/verified-only")
    async def verified_only(u: CurrentUser = Depends(verified_user)):
        return {"id": u.id}

    student = await login(api, await register(api))
    faculty = await login(api, await register(api, "faculty"))
    unverified = await login(api, await register(api, verify=False))

    r = await api.get("/_t/faculty-only", headers=bearer(student))
    assert r.status_code == 403 and r.json()["error"]["code"] == "wrong_role"
    r = await api.get("/_t/faculty-only", headers=bearer(faculty))
    assert r.status_code == 200 and r.json()["id"] == faculty["user"]["id"]
    assert (await api.get("/_t/faculty-only")).status_code == 401

    r = await api.get("/_t/verified-only", headers=bearer(unverified))
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_not_verified"
    assert (await api.get("/_t/verified-only", headers=bearer(student))).status_code == 200


# ---------------------------------------------------------------- F5: Redis-backed rate limiting

@pytest.mark.redis
async def test_rate_limit_shared_through_redis():
    if not TEST_MONGODB_URI or not TEST_REDIS_URL:
        pytest.skip("set TEST_MONGODB_URI and TEST_REDIS_URL")
    name = f"sta_p02_{uuid.uuid4().hex[:10]}"
    s = make_settings(mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True, mongodb_timeout_ms=5000,
                      redis_url=TEST_REDIS_URL, rate_limit_enabled=True)
    ip = f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"  # fresh per-IP counter
    MEMORY_OUTBOX.clear()
    ratelimit._backends.pop(TEST_REDIS_URL, None)  # no client bound to another test's event loop
    app = create_app(s)
    async with app.router.lifespan_context(app):
        try:
            transport = httpx.ASGITransport(app=app, client=(ip, 5000))
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
                email = f"rl{uuid.uuid4().hex[:8]}@cuivehari.edu.pk"
                codes = [(await c.post("/auth/forgot-password", json={"email": email})).status_code for _ in range(6)]
                assert codes == [200] * 5 + [429]
            # the counters live in Redis (shared by every API instance), not in this process
            import redis.asyncio as redis
            r = redis.from_url(TEST_REDIS_URL)
            keys = [k.decode() for k in await r.keys(f"sta:rl:forgot:*{ip}*")]
            ttls = [await r.ttl(k) for k in keys]
            assert keys and all(0 < t <= 3601 for t in ttls), (keys, ttls)
            await r.aclose()
            # a second, independent client of the same Redis sees the same window
            other = ratelimit._Redis(TEST_REDIS_URL)
            assert await other.hit(f"forgot:ip:{ip}", 5, 3600) is False
            await other.r.aclose()
        finally:
            await mongo.client.drop_database(name)
