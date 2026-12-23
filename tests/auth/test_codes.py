"""Email verification and password reset with one-time codes - real MongoDB."""
import pytest

from app.core import clock
from app.core.email import MEMORY_OUTBOX
from database import C

from .conftest import PASSWORD, bearer, last_code, login, register

pytestmark = pytest.mark.mongodb


async def test_email_verification(api, db):
    b = await register(api, verify=False)
    code = last_code(b["email"], "verify")
    assert len(code) == 6 and code.isdigit()
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": code})
    assert r.status_code == 200 and r.json()["data"] == {"message": "email verified"}  # no account data
    user = await db[C.USERS].find_one({"email": b["email"]})
    assert user["email_verified"] is True and user["email_verified_at"] is not None
    assert await db[C.VERIFICATION_TOKENS].count_documents({}) == 0  # consumed


async def test_verify_email_does_not_disclose_verified_accounts(api, db):
    """Regression: an already-verified address used to answer 200 + full profile for ANY code,
    letting an unauthenticated caller read profiles and confirm which emails have accounts."""
    b = await register(api)  # registered and verified
    answers = []
    for email in (b["email"], "ghost@cuivehari.edu.pk"):
        r = await api.post("/auth/verify-email", json={"email": email, "code": "000000"})
        answers.append((r.status_code, r.json()["error"]["code"], r.json()["error"]["message"], r.json()["data"]))
    assert answers[0] == answers[1] == (400, "invalid_code", answers[0][2], None)
    for field in (b["username"], b["registration_number"], b["full_name"]):
        assert field not in r.text


async def test_wrong_code_and_attempt_limit(api):
    b = await register(api, verify=False)
    good = last_code(b["email"], "verify")
    bad = f"{(int(good) + 1) % 1_000_000:06d}"
    for _ in range(5):
        r = await api.post("/auth/verify-email", json={"email": b["email"], "code": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_code"
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": good})  # 6th attempt: locked
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_attempts"
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": good})
    assert r.status_code == 400  # code destroyed; must request a new one
    await api.post("/auth/resend-verification", json={"email": b["email"]})
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": last_code(b["email"], "verify")})
    assert r.status_code == 200


async def test_verification_code_expiry_and_resend_replaces_code(api, db):
    b = await register(api, verify=False)
    first = last_code(b["email"], "verify")
    n = len(MEMORY_OUTBOX)
    r = await api.post("/auth/resend-verification", json={"email": b["email"]})
    assert r.status_code == 200, r.text  # regression: the 2nd code for an account used to fail with a 500
    assert len(MEMORY_OUTBOX) == n + 1  # a new email really went out
    second = last_code(b["email"], "verify")
    assert await db[C.VERIFICATION_TOKENS].count_documents({}) == 1  # replaced, not added
    if first != second:  # the old code no longer works (one active code per account)
        r = await api.post("/auth/verify-email", json={"email": b["email"], "code": first})
        assert r.status_code == 400
    clock.advance(31 * 60)
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": second})
    assert r.status_code == 400 and r.json()["error"]["code"] == "code_expired"


async def test_codes_are_per_account(api):
    a = await register(api, verify=False)
    b = await register(api, verify=False)
    r = await api.post("/auth/verify-email", json={"email": b["email"], "code": last_code(a["email"], "verify")})
    if last_code(a["email"], "verify") != last_code(b["email"], "verify"):
        assert r.status_code == 400


async def test_no_account_enumeration(api):
    b = await register(api)
    n = len(MEMORY_OUTBOX)
    r1 = await api.post("/auth/forgot-password", json={"email": b["email"]})
    r2 = await api.post("/auth/forgot-password", json={"email": "ghost@cuivehari.edu.pk"})
    assert r1.status_code == r2.status_code == 200 and r1.json()["data"] == r2.json()["data"]
    assert len(MEMORY_OUTBOX) == n + 1  # only the real account got an email
    r3 = await api.post("/auth/resend-verification", json={"email": "ghost@cuivehari.edu.pk"})
    assert r3.status_code == 200
    r4 = await api.post("/auth/verify-email", json={"email": "ghost@cuivehari.edu.pk", "code": "123456"})
    assert r4.status_code == 400 and r4.json()["error"]["code"] == "invalid_code"


async def test_password_reset_full_flow(api, db):
    b = await register(api)
    phone = await login(api, b)
    await api.post("/auth/forgot-password", json={"email": b["email"]})
    code = last_code(b["email"], "reset")
    r = await api.post("/auth/reset-password", json={"email": b["email"], "code": code,
                                                     "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    assert r.status_code == 200, r.text
    # every existing session is ended: access token (token_version) and refresh tokens
    r = await api.get("/users/me", headers=bearer(phone))
    assert r.status_code == 401 and r.json()["error"]["code"] == "session_revoked"
    assert (await api.post("/auth/refresh", json={"refresh_token": phone["refresh_token"]})).status_code == 401
    assert (await api.post("/auth/login", json={"login": b["username"], "password": PASSWORD})).status_code == 401
    assert (await api.post("/auth/login", json={"login": b["username"], "password": "BrandNew2026"})).status_code == 200
    # single use
    r = await api.post("/auth/reset-password", json={"email": b["email"], "code": code,
                                                     "new_password": "Another2026x", "confirm_password": "Another2026x"})
    assert r.status_code == 400
    assert await db[C.PASSWORD_RESET_TOKENS].count_documents({}) == 0


async def test_password_reset_expiry_and_validation(api):
    b = await register(api)
    await api.post("/auth/forgot-password", json={"email": b["email"]})
    code = last_code(b["email"], "reset")
    r = await api.post("/auth/reset-password", json={"email": b["email"], "code": code,
                                                     "new_password": "weak", "confirm_password": "weak"})
    assert r.status_code == 422
    clock.advance(16 * 60)
    r = await api.post("/auth/reset-password", json={"email": b["email"], "code": code,
                                                     "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "code_expired"


async def test_reset_also_verifies_email(api):
    b = await register(api, verify=False)
    await api.post("/auth/forgot-password", json={"email": b["email"]})
    await api.post("/auth/reset-password", json={"email": b["email"], "code": last_code(b["email"], "reset"),
                                                 "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    t = (await api.post("/auth/login", json={"login": b["username"], "password": "BrandNew2026"})).json()["data"]
    assert t["user"]["email_verified"] is True


async def test_codes_stored_hashed(api, db):
    b = await register(api, verify=False)
    code = last_code(b["email"], "verify")
    doc = await db[C.VERIFICATION_TOKENS].find_one({})
    assert code not in str(doc) and len(doc["code_hash"]) == 64


async def test_repeated_forgot_password_replaces_code_and_resets_attempts(api, db):
    """Regression for the immutable-_id upsert bug: every forgot-password after the first returned 500."""
    b = await register(api)
    for _ in range(3):
        r = await api.post("/auth/forgot-password", json={"email": b["email"]})
        assert r.status_code == 200, r.text
    assert await db[C.PASSWORD_RESET_TOKENS].count_documents({}) == 1
    doc = await db[C.PASSWORD_RESET_TOKENS].find_one({})
    code = last_code(b["email"], "reset")
    bad = f"{(int(code) + 1) % 1_000_000:06d}"
    await api.post("/auth/reset-password", json={"email": b["email"], "code": bad,
                                                 "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    await api.post("/auth/forgot-password", json={"email": b["email"]})
    again = await db[C.PASSWORD_RESET_TOKENS].find_one({})
    assert again["_id"] == doc["_id"] and again["attempts"] == 0  # new code, fresh attempt budget
    r = await api.post("/auth/reset-password", json={"email": b["email"], "code": last_code(b["email"], "reset"),
                                                     "new_password": "BrandNew2026", "confirm_password": "BrandNew2026"})
    assert r.status_code == 200, r.text
