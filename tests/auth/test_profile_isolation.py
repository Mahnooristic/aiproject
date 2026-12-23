"""Profile read/update, password change, account deletion and cross-account isolation - real MongoDB."""
import pytest

from database import C

from .conftest import PASSWORD, bearer, login, register

pytestmark = pytest.mark.mongodb


async def test_get_profile_student_and_faculty(api):
    s = await register(api)
    f = await register(api, "faculty")
    ps = (await api.get("/users/me", headers=bearer(await login(api, s)))).json()["data"]
    pf = (await api.get("/users/me", headers=bearer(await login(api, f)))).json()["data"]
    assert ps["role"] == "student" and ps["student"]["batch"] == "SP25" and ps["username"] == s["username"]
    assert pf["role"] == "faculty" and pf["faculty"]["employee_id"] == f["employee_id"]
    assert "password_hash" not in str(ps) and "token_version" not in str(ps)


async def test_update_profile_student(api, db):
    s = await register(api)  # SP25-BCS-nnn
    t = await login(api, s)
    r = await api.put("/users/me", headers=bearer(t), json={"full_name": " Ayesha  Noor ", "section": "b",
                                                            "batch": "sp25", "program": "bcs"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["full_name"] == "Ayesha Noor" and d["student"]["section"] == "B" and d["student"]["batch"] == "SP25"
    assert d["student"]["program"] == "BCS"
    r = await api.put("/users/me", headers=bearer(t), json={"section": ""})  # clear section
    assert r.json()["data"]["student"]["section"] is None
    prof = await db[C.STUDENT_PROFILES].find_one({"user_id": t["user"]["id"]})
    assert prof["section"] is None and prof["batch"] == "SP25"


async def test_profile_batch_program_must_match_cui_registration_number(api, db):
    """Registration enforces SP25-BCS-001 <-> batch SP25 / program BCS; editing must not bypass it."""
    s = await register(api)
    t = await login(api, s)
    before = await db[C.STUDENT_PROFILES].find_one({"user_id": t["user"]["id"]})
    for change, bad in (({"batch": "FA24"}, ["batch"]), ({"program": "BSE"}, ["program"]),
                        ({"batch": "FA24", "program": "BSE", "full_name": "Changed Name"}, ["batch", "program"])):
        r = await api.put("/users/me", headers=bearer(t), json=change)
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error", r.text
        assert sorted(x["field"] for x in r.json()["error"]["details"]) == bad
    after = await db[C.STUDENT_PROFILES].find_one({"user_id": t["user"]["id"]})
    assert after == before  # nothing partially applied
    user = await db[C.USERS].find_one({"_id": t["user"]["id"]})
    assert user["full_name"] == s["full_name"]  # the rejected request did not change the name either


async def test_profile_batch_editable_for_non_cui_registration_number(api, db):
    s = await register(api, registration_number="VHR/2025/0042")  # free-form number: no batch/program encoded
    t = await login(api, s)
    r = await api.put("/users/me", headers=bearer(t), json={"batch": "FA24", "program": "BSE"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["student"]["batch"] == "FA24" and r.json()["data"]["student"]["program"] == "BSE"


async def test_update_profile_faculty_and_role_restrictions(api):
    f = await register(api, "faculty")
    t = await login(api, f)
    r = await api.put("/users/me", headers=bearer(t), json={"department": "Mathematics"})
    assert r.status_code == 200 and r.json()["data"]["department"] == "Mathematics"
    r = await api.put("/users/me", headers=bearer(t), json={"section": "A"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "wrong_role"


@pytest.mark.parametrize("field,value", [("email", "new@cuivehari.edu.pk"), ("username", "hacker"), ("role", "faculty"),
                                         ("registration_number", "SP25-BCS-999"), ("id", "someone-else"),
                                         ("user_id", "someone-else"), ("email_verified", True), ("password_hash", "x")])
async def test_identity_fields_cannot_be_edited(api, field, value):
    s = await register(api)
    t = await login(api, s)
    r = await api.put("/users/me", headers=bearer(t), json={field: value})
    assert r.status_code == 422, field
    me = (await api.get("/users/me", headers=bearer(t))).json()["data"]
    assert me["email"] == s["email"] and me["username"] == s["username"] and me["role"] == "student"


async def test_profile_validation(api):
    t = await login(api, await register(api))
    for body in ({"full_name": "x"}, {"batch": "2025"}, {"program": "1"}):
        assert (await api.put("/users/me", headers=bearer(t), json=body)).status_code == 422


async def test_change_password(api):
    s = await register(api)
    phone, tablet = await login(api, s), await login(api, s)
    r = await api.put("/users/me/password", headers=bearer(phone),
                      json={"current_password": "Wrong2026x", "new_password": "NewPass2026", "confirm_password": "NewPass2026"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_password"
    r = await api.put("/users/me/password", headers=bearer(phone),
                      json={"current_password": PASSWORD, "new_password": "NewPass2026", "confirm_password": "NewPass2026"})
    assert r.status_code == 200, r.text
    fresh = r.json()["data"]
    assert (await api.get("/users/me", headers=bearer(fresh))).status_code == 200      # this device stays signed in
    assert (await api.get("/users/me", headers=bearer(phone))).status_code == 401      # old access tokens dead
    assert (await api.get("/users/me", headers=bearer(tablet))).status_code == 401
    assert (await api.post("/auth/refresh", json={"refresh_token": tablet["refresh_token"]})).status_code == 401
    assert (await api.post("/auth/login", json={"login": s["username"], "password": "NewPass2026"})).status_code == 200
    r = await api.put("/users/me/password", headers=bearer(fresh),
                      json={"current_password": "NewPass2026", "new_password": "NewPass2026", "confirm_password": "NewPass2026"})
    assert r.status_code == 422  # must differ


async def test_account_deletion(api, db):
    s = await register(api)
    other = await register(api, "faculty")
    t = await login(api, s)
    t_other = await login(api, other)
    uid = t["user"]["id"]
    r = await api.request("DELETE", "/users/me", headers=bearer(t), json={"password": "Wrong2026x"})
    assert r.status_code == 400
    r = await api.request("DELETE", "/users/me", headers=bearer(t), json={"password": PASSWORD})
    assert r.status_code == 200, r.text
    assert await db[C.USERS].count_documents({"_id": uid}) == 0
    for coll in (C.STUDENT_PROFILES, C.REFRESH_TOKENS, C.VERIFICATION_TOKENS, C.PASSWORD_RESET_TOKENS):
        assert await db[coll].count_documents({"user_id": uid}) == 0, coll
    assert (await api.get("/users/me", headers=bearer(t))).status_code == 401
    assert (await api.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401
    assert (await api.post("/auth/login", json={"login": s["username"], "password": PASSWORD})).status_code == 401
    # the other account is untouched
    assert (await api.get("/users/me", headers=bearer(t_other))).status_code == 200
    # identifiers can be registered again afterwards
    assert (await api.post("/auth/register/student", json={**s})).status_code == 201


async def test_accounts_are_isolated(api):
    """Each token resolves only to its own account; identity can never come from the request."""
    a, b = await register(api), await register(api)
    ta, tb = await login(api, a), await login(api, b)
    me_a = (await api.get("/users/me", headers=bearer(ta))).json()["data"]
    me_b = (await api.get("/users/me", headers=bearer(tb))).json()["data"]
    assert me_a["id"] != me_b["id"] and me_a["username"] == a["username"] and me_b["username"] == b["username"]
    # a client-supplied id is ignored (query) or rejected (body)
    r = await api.get(f"/users/me?user_id={me_b['id']}", headers=bearer(ta))
    assert r.json()["data"]["id"] == me_a["id"]
    r = await api.put("/users/me", headers=bearer(ta), json={"id": me_b["id"], "full_name": "Takeover Attempt"})
    assert r.status_code == 422
    # A's changes never touch B
    await api.put("/users/me", headers=bearer(ta), json={"full_name": "Only Alice Changed"})
    assert (await api.get("/users/me", headers=bearer(tb))).json()["data"]["full_name"] == me_b["full_name"]
    # A logging out / changing password does not affect B
    await api.put("/users/me/password", headers=bearer(ta),
                  json={"current_password": PASSWORD, "new_password": "Changed2026x", "confirm_password": "Changed2026x"})
    assert (await api.get("/users/me", headers=bearer(tb))).status_code == 200
    assert (await api.post("/auth/refresh", json={"refresh_token": tb["refresh_token"]})).status_code == 200
    # B's refresh token cannot log out A
    await api.post("/auth/logout", json={"refresh_token": tb["refresh_token"], "all_devices": True})
    login_a = await login(api, {**a, "new_password": "Changed2026x"})
    assert (await api.post("/auth/refresh", json={"refresh_token": login_a["refresh_token"]})).status_code == 200
