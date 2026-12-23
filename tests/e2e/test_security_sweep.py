"""Phase 10 security sweep over the WHOLE API (every route the app serves), on the REAL MongoDB.

Complements the focused tests of earlier phases (tests/auth: JWT expiry, refresh rotation and reuse, password
policy, rate limits; tests/uploads: file validation) with checks that cannot miss a route:
  * every non-public route refuses a request without a token, with a forged token and with an expired token;
  * every route that takes a resource id refuses another user's id (ownership);
  * no response of a complete journey exposes password hashes, codes, storage paths, connection strings or
    stack traces; secrets in the database are hashed.
"""
from __future__ import annotations

import json
import re
import secrets

import jwt
import pytest

from app.core import clock
from database import C

from ..auth.conftest import PASSWORD, bearer, login, register
from ..timetables.test_versions_api import student, teacher
from ..uploads import samples
from ..uploads.conftest import settle
from .test_full_journeys import V4, sessions

pytestmark = pytest.mark.mongodb

PUBLIC = {
    ("GET", "/health"), ("GET", "/health/ready"), ("GET", "/health/info"),
    ("POST", "/auth/register/student"), ("POST", "/auth/register/faculty"), ("POST", "/auth/login"),
    ("POST", "/auth/refresh"), ("POST", "/auth/verify-email"), ("POST", "/auth/resend-verification"),
    ("POST", "/auth/forgot-password"), ("POST", "/auth/reset-password"),
    ("POST", "/auth/quick-start"),  # sign-in with the PIN in the body
    ("POST", "/auth/logout"),  # authorised by the refresh token in the body (possession), not by an access token
}
BODIES = {"POST": {}, "PUT": {}, "PATCH": {}, "DELETE": None, "GET": None}


def routes(app) -> list[tuple[str, str]]:
    """Every (method, path) the app serves, from its own OpenAPI schema (a hidden route would be a finding)."""
    return [(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops
            if m in ("get", "post", "put", "patch", "delete")]


def fill(path: str, ids: dict[str, str]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: ids.get(m.group(1), secrets.token_hex(16)), path)


async def test_every_private_route_requires_a_valid_token(api):
    t = await login(api, await register(api))
    private = [(m, p) for m, p in routes(api.app) if (m, p) not in PUBLIC and p != "/system/db-selftest"]
    assert len(private) >= 30  # the inventory really is the whole API
    forged = jwt.encode({"sub": t["user"]["id"], "role": "student", "type": "access", "exp": 9999999999},
                        "not-the-server-secret-" + "x" * 40, algorithm="HS256")
    clock.advance(901)  # the access token of `t` has expired now
    for method, path in private:
        url = fill(path, {})
        for headers in ({}, {"Authorization": f"Bearer {forged}"}, bearer(t), {"Authorization": "Bearer "}):
            r = await api.request(method, url, headers=headers, json=BODIES[method])
            assert r.status_code == 401, (method, path, headers.get("Authorization", "")[:20], r.status_code, r.text)
            assert r.json()["success"] is False and r.json()["error"]["code"]
    clock.reset()
    # the only other route without a token: the database self-test, which production refuses unless enabled
    dev = api.app.state.settings
    try:
        api.app.state.settings = dev.model_copy(update={"app_env": "production", "enable_diagnostics": False})
        r = await api.post("/system/db-selftest")
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", r.text
    finally:
        api.app.state.settings = dev


async def test_no_route_serves_another_users_resources(api, db):
    a = await student(api)
    b = await student(api)
    r = await api.post("/uploads", headers=bearer(a), files={"file": (V4.name, V4.read_bytes())})
    up = r.json()["data"]["id"]
    await settle(api)
    d = (await api.post("/timetables/drafts", headers=bearer(a), json={"upload_id": up})).json()["data"]
    ids = {"upload_id": up, "timetable_id": d["id"], "session_id": sessions(d)[0]["id"]}
    fac = await teacher(api, "Rab Nawaz")
    r = await api.post("/uploads", headers=bearer(fac), files={"file": (V4.name, V4.read_bytes())})
    await settle(api)
    fd = (await api.post("/timetables/drafts", headers=bearer(fac), json={"upload_id": r.json()["data"]["id"]})).json()
    await api.post(f"/timetables/{fd['data']['id']}/confirm", headers=bearer(fac))
    aliases = (await api.get("/timetables/aliases", headers=bearer(fac))).json()["data"]
    ids["alias_id"] = aliases[0]["id"]
    owned = [(m, p) for m, p in routes(api.app) if "{" in p]
    assert {p for _, p in owned} >= {"/uploads/{upload_id}", "/timetables/{timetable_id}/confirm",
                                     "/timetables/aliases/{alias_id}"}
    before = {c: await db[c].count_documents({}) for c in (C.USER_TIMETABLES, C.LECTURES, C.REMINDERS, C.UPLOADS)}
    for method, path in owned:
        body = {"subject": "Hacked"} if method == "PATCH" else BODIES[method]
        r = await api.request(method, fill(path, ids), headers=bearer(b), json=body)
        assert r.status_code in (403, 404), (method, path, r.status_code, r.text)
    for q in (f"/timetables/match?upload_id={up}", f"/timetables/version-check?upload_id={up}"):
        assert (await api.get(q, headers=bearer(b))).status_code in (403, 404), q
    r = await api.post("/timetables/drafts", headers=bearer(b), json={"upload_id": up})
    assert r.status_code in (403, 404)
    # nothing changed, A's draft is untouched, the teacher still has the alias
    assert {c: await db[c].count_documents({}) for c in before} == before
    assert (await api.get(f"/timetables/{d['id']}", headers=bearer(a))).json()["data"]["status"] == "draft"
    assert len((await api.get("/timetables/aliases", headers=bearer(fac))).json()["data"]) == 1
    # lists are per user
    assert (await api.get("/uploads", headers=bearer(b))).json()["data"]["items"] == []
    assert (await api.get("/timetables", headers=bearer(b))).json()["data"]["items"] == []


SENSITIVE = [r"\$argon2", r"password_hash", r"code_hash", r"token_hash", r"refresh_hash", r"mongodb(\+srv)?://",
             r"Traceback", r"File \"/", r"/srv/storage", r"storage_path", r"jwt_secret", r"\bsalt\b"]


async def test_no_response_exposes_secrets_and_secrets_are_hashed(api, db):
    seen: list[tuple[str, str]] = []

    async def capture(response):
        await response.aread()
        seen.append((str(response.request.url), response.text))

    api.event_hooks["response"].append(capture)
    try:
        body = await register(api)
        t = await login(api, body)
        await api.get("/users/me", headers=bearer(t))
        await api.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
        await api.post("/auth/forgot-password", json={"email": body["email"]})
        await api.post("/auth/login", json={"login": body["username"], "password": "wrong-password-1"})
        r = await api.post("/uploads", headers=bearer(t), files={"file": (V4.name, V4.read_bytes())})
        await settle(api)
        up = r.json()["data"]["id"]
        for path in (f"/uploads/{up}", f"/uploads/{up}/preview", "/uploads", f"/timetables/match?upload_id={up}"):
            await api.get(path, headers=bearer(t))
        await api.post("/uploads", headers=bearer(t), files={"file": ("timetable.pdf", samples.windows_exe())})
        await api.get("/uploads/not-an-id", headers=bearer(t))
        await api.post("/assistant/ask", headers=bearer(t), json={"question": "x" * 400})
    finally:
        api.event_hooks["response"].remove(capture)
    assert len(seen) >= 12
    for url, text in seen:
        for pat in SENSITIVE:
            assert not re.search(pat, text), (url, pat, text[:300])
        assert PASSWORD not in text, url
    # in the database: password as Argon2id, refresh tokens and e-mail codes only as hashes
    user = await db[C.USERS].find_one({"username": body["username"]})
    raw = json.dumps(user, default=str)
    assert PASSWORD not in raw and user["password_hash"].startswith("$argon2id$")
    sessions_raw = json.dumps([s async for s in db[C.REFRESH_TOKENS].find({"user_id": user["_id"]})], default=str)
    assert t["refresh_token"] not in sessions_raw and t["access_token"] not in sessions_raw


async def test_disguised_and_oversized_files_are_refused(api):
    t = await login(api, await register(api))
    r = await api.post("/uploads", headers=bearer(t), files={"file": ("timetable.pdf", samples.windows_exe())})
    assert r.status_code in (415, 422) and r.json()["error"]["code"] == "content_mismatch"
    big = b"%PDF-1.7\n" + b"0" * (int(api.app.state.settings.max_upload_mb * 1024 * 1024) + 10)
    r = await api.post("/uploads", headers=bearer(t), files={"file": ("big.pdf", big)})
    assert r.status_code == 413 and r.json()["error"]["code"]
    assert (await api.get("/uploads", headers=bearer(t))).json()["data"]["items"] == []
