"""Login, JWT access tokens, refresh rotation, remember session, logout, expiry, unauthorized access."""
from datetime import datetime

import jwt
import pytest

from app.core import clock
from database import C

from .conftest import PASSWORD, bearer, login, register

pytestmark = pytest.mark.mongodb


async def test_login_with_username_or_email(api, db):
    b = await register(api)
    t = await login(api, b)
    assert t["token_type"] == "bearer" and t["expires_in"] == 900 and t["user"]["username"] == b["username"]
    r = await api.post("/auth/login", json={"login": b["email"].upper(), "password": PASSWORD})
    assert r.status_code == 200
    claims = jwt.decode(t["access_token"], options={"verify_signature": False})
    assert (claims["sub"], claims["role"], claims["type"], claims["aud"]) == (t["user"]["id"], "student", "access", "smart-timetable-app")
    assert (await db[C.USERS].find_one({"_id": t["user"]["id"]}))["last_login_at"] is not None


async def test_login_failures_are_generic(api):
    b = await register(api)
    for body in ({"login": b["username"], "password": "Wrong2026x"}, {"login": "nobody", "password": PASSWORD},
                 {"login": "nobody@cuivehari.edu.pk", "password": PASSWORD}):
        r = await api.post("/auth/login", json=body)
        assert r.status_code == 401
        assert r.json()["error"] == {"code": "invalid_credentials", "message": "invalid username/email or password", "details": []}


async def test_unverified_user_can_log_in_and_sees_flag(api):
    b = await register(api, verify=False)
    t = await login(api, b)
    assert t["user"]["email_verified"] is False


async def test_remember_session_lifetimes(api):
    b = await register(api)
    long_ = await login(api, b, remember=True)
    short = await login(api, b, remember=False)
    now = clock.utcnow()
    days = lambda t: (datetime.fromisoformat(t["refresh_expires_at"]) - now).total_seconds() / 86400
    assert 29.9 < days(long_) <= 30 and long_["remember_me"] is True
    assert 0.9 < days(short) <= 1 and short["remember_me"] is False


async def test_access_token_expiration(api):
    b = await register(api)
    t = await login(api, b)
    assert (await api.get("/users/me", headers=bearer(t))).status_code == 200
    clock.advance(901)
    r = await api.get("/users/me", headers=bearer(t))
    assert r.status_code == 401 and r.json()["error"]["code"] == "token_expired"


async def test_refresh_rotation(api, db):
    b = await register(api)
    t1 = await login(api, b)
    clock.advance(901)  # access token expired, refresh token still valid
    r = await api.post("/auth/refresh", json={"refresh_token": t1["refresh_token"]})
    assert r.status_code == 200, r.text
    t2 = r.json()["data"]
    assert t2["refresh_token"] != t1["refresh_token"] and t2["access_token"] != t1["access_token"]
    assert (await api.get("/users/me", headers=bearer(t2))).status_code == 200
    # the stored rotation chain
    docs = [d async for d in db[C.REFRESH_TOKENS].find({"user_id": t1["user"]["id"]})]
    assert len(docs) == 2 and len({d["family_id"] for d in docs}) == 1
    assert sum(1 for d in docs if d["used_at"]) == 1
    assert t1["refresh_token"] not in str(docs)  # only hashes are stored


async def test_refresh_reuse_revokes_the_family(api):
    b = await register(api)
    t1 = await login(api, b)
    other_device = await login(api, b)
    t2 = (await api.post("/auth/refresh", json={"refresh_token": t1["refresh_token"]})).json()["data"]
    r = await api.post("/auth/refresh", json={"refresh_token": t1["refresh_token"]})  # replay of a rotated token
    assert r.status_code == 401 and r.json()["error"]["code"] == "refresh_token_reused"
    r = await api.post("/auth/refresh", json={"refresh_token": t2["refresh_token"]})  # the thief's chain is dead too
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_revoked"
    r = await api.post("/auth/refresh", json={"refresh_token": other_device["refresh_token"]})  # other device unaffected
    assert r.status_code == 200


async def test_refresh_token_expiry(api):
    b = await register(api)
    t = await login(api, b, remember=False)
    clock.advance(25 * 3600)
    r = await api.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "refresh_token_expired"


async def test_logout_ends_this_session_only(api):
    b = await register(api)
    phone, tablet = await login(api, b), await login(api, b)
    r = await api.post("/auth/logout", json={"refresh_token": phone["refresh_token"]})
    assert r.status_code == 200
    r = await api.post("/auth/refresh", json={"refresh_token": phone["refresh_token"]})
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_revoked"
    assert (await api.post("/auth/refresh", json={"refresh_token": tablet["refresh_token"]})).status_code == 200
    assert (await api.post("/auth/logout", json={"refresh_token": phone["refresh_token"]})).status_code == 200  # idempotent


async def test_logout_all_devices(api):
    b = await register(api)
    phone, tablet = await login(api, b), await login(api, b)
    assert (await api.post("/auth/logout", json={"refresh_token": phone["refresh_token"], "all_devices": True})).status_code == 200
    for t in (phone, tablet):
        assert (await api.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401


async def test_invalid_refresh_token(api):
    r = await api.post("/auth/refresh", json={"refresh_token": "x" * 64})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_refresh_token"


async def test_unauthorized_access(api):
    b = await register(api)
    t = await login(api, b)
    s = api.app.state.settings
    claims = jwt.decode(t["access_token"], options={"verify_signature": False})
    cases = {
        "no header": {},
        "wrong scheme": {"Authorization": f"Basic {t['access_token']}"},
        "garbage": {"Authorization": "Bearer not.a.jwt"},
        "forged signature": {"Authorization": "Bearer " + jwt.encode({**claims, "role": "faculty"}, "x" * 48, algorithm="HS256")},
        "wrong audience": {"Authorization": "Bearer " + jwt.encode({**claims, "aud": "other"}, s.jwt_secret, algorithm="HS256")},
        "refresh token used as access": {"Authorization": f"Bearer {t['refresh_token']}"},
        "wrong type": {"Authorization": "Bearer " + jwt.encode({**claims, "type": "refresh"}, s.jwt_secret, algorithm="HS256")},
        "alg none": {"Authorization": "Bearer " + jwt.encode({**claims}, None, algorithm="none")},
    }
    for name, headers in cases.items():
        for method, path in (("GET", "/users/me"), ("PUT", "/users/me"), ("PUT", "/users/me/password"), ("DELETE", "/users/me")):
            r = await api.request(method, path, headers=headers, json={})
            assert r.status_code == 401, (name, path, r.status_code)
            assert r.json()["error"]["code"] in ("not_authenticated", "invalid_token"), (name, r.json())


async def test_role_claim_must_match_account(api):
    """A validly signed token whose role differs from the account is refused (no privilege games)."""
    b = await register(api)
    t = await login(api, b)
    s = api.app.state.settings
    claims = jwt.decode(t["access_token"], options={"verify_signature": False})
    forged = jwt.encode({**claims, "role": "faculty"}, s.jwt_secret, algorithm="HS256")
    r = await api.get("/users/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_revoked"


async def test_rate_limit_on_login(api):
    api.app.state.settings.rate_limit_enabled = True
    codes = [(await api.post("/auth/login", json={"login": "nobody", "password": "Wrong2026x"})).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
