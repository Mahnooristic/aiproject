"""Registration (student / faculty), validation, duplicates and atomicity - real MongoDB."""
import pytest

from database import C

from .conftest import PASSWORD, faculty_body, register, student_body

pytestmark = pytest.mark.mongodb


async def test_student_registration_stores_user_and_profile(api, db):
    body = student_body(full_name="  Ayesha   Khan ", email="Ayesha.Khan@CUIVehari.edu.pk", username="Ayesha.K",
                        registration_number="sp25-bcs-101", program="bcs", batch="sp25", section="b")
    r = await api.post("/auth/register/student", json=body)
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    u = d["user"]
    assert d["verification_required"] is True
    assert (u["role"], u["full_name"], u["email"], u["username"], u["email_verified"]) == \
        ("student", "Ayesha Khan", "ayesha.khan@cuivehari.edu.pk", "ayesha.k", False)
    assert u["student"]["registration_number"] == "SP25-BCS-101" and u["student"]["section"] == "B"
    assert u["student"]["terms_accepted_at"] and u["faculty"] is None
    raw = await db[C.USERS].find_one({"_id": u["id"]})
    assert raw["password_hash"].startswith("$argon2id$") and PASSWORD not in str(raw)
    prof = await db[C.STUDENT_PROFILES].find_one({"user_id": u["id"]})
    assert (prof["program"], prof["batch"], prof["terms_version"]) == ("BCS", "SP25", "2026-12")
    assert await db[C.VERIFICATION_TOKENS].count_documents({"user_id": u["id"]}) == 1


async def test_faculty_registration(api, db):
    r = await api.post("/auth/register/faculty", json=faculty_body(employee_id="cui-vhr-0042", full_name="Hina Javed"))
    assert r.status_code == 201, r.text
    u = r.json()["data"]["user"]
    assert u["role"] == "faculty" and u["faculty"] == {"employee_id": "CUI-VHR-0042"} and u["student"] is None
    assert await db[C.FACULTY_PROFILES].count_documents({"user_id": u["id"]}) == 1
    assert await db[C.STUDENT_PROFILES].count_documents({}) == 0


async def test_single_section_batch_without_section(api):
    r = await api.post("/auth/register/student", json=student_body(batch="SP26", registration_number="SP26-BCS-900", section=""))
    assert r.status_code == 201 and r.json()["data"]["user"]["student"]["section"] is None


@pytest.mark.parametrize("over,field", [
    ({"accept_terms": False}, "accept_terms"),
    ({"confirm_password": "Different2026"}, None),
    ({"password": "short1", "confirm_password": "short1"}, None),
    ({"password": "onlyletters", "confirm_password": "onlyletters"}, None),
    ({"password": "password123", "confirm_password": "password123"}, None),
    ({"batch": "2025"}, "batch"),
    ({"username": "a"}, "username"),
    ({"email": "not-an-email"}, "email"),
    ({"registration_number": "FA24-BCS-001"}, None),  # contradicts batch SP25
    ({"program": "B1"}, "program"),
    ({"role": "faculty"}, "role"),  # unknown fields rejected (cannot self-assign anything)
])
async def test_student_validation(api, over, field):
    r = await api.post("/auth/register/student", json=student_body(**over))
    assert r.status_code == 422, (over, r.text)
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    if field:
        assert field in [d["field"] for d in err["details"]]


async def test_student_required_fields(api):
    for missing in ("full_name", "registration_number", "email", "username", "department", "program", "batch",
                    "password", "confirm_password", "accept_terms"):
        b = student_body()
        b.pop(missing)
        r = await api.post("/auth/register/student", json=b)
        assert r.status_code == 422 and missing in [d["field"] for d in r.json()["error"]["details"]], missing


async def test_faculty_required_fields(api):
    for missing in ("full_name", "employee_id", "department", "email", "username", "password", "confirm_password"):
        b = faculty_body()
        b.pop(missing)
        r = await api.post("/auth/register/faculty", json=b)
        assert r.status_code == 422, missing


@pytest.mark.parametrize("field,dup", [
    ("email", lambda b: {"email": b["email"].upper()}),               # case-insensitive
    ("username", lambda b: {"username": b["username"].upper()}),
    ("registration_number", lambda b: {"registration_number": b["registration_number"].lower()}),
])
async def test_duplicates_are_rejected(api, db, field, dup):
    first = await register(api, verify=False)
    again = student_body(**dup(first))
    r = await api.post("/auth/register/student", json=again)
    assert r.status_code == 409, r.text
    e = r.json()["error"]
    assert e["code"] == "already_registered" and e["details"][0]["field"] == field
    # atomic: no orphan user / profile from the failed attempt
    assert await db[C.USERS].count_documents({}) == 1
    assert await db[C.STUDENT_PROFILES].count_documents({}) == 1


async def test_duplicate_employee_id_and_cross_role_email(api, db):
    f = await register(api, "faculty", verify=False)
    r = await api.post("/auth/register/faculty", json=faculty_body(employee_id=f["employee_id"]))
    assert r.status_code == 409 and r.json()["error"]["details"][0]["field"] == "employee_id"
    r = await api.post("/auth/register/student", json=student_body(email=f["email"]))
    assert r.status_code == 409 and r.json()["error"]["details"][0]["field"] == "email"
    assert await db[C.USERS].count_documents({}) == 1


async def test_allowed_email_domains(api):
    api.app.state.settings.allowed_email_domains = ["cuivehari.edu.pk"]
    r = await api.post("/auth/register/student", json=student_body(email="someone@gmail.com"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "email_domain_not_allowed"
    assert (await api.post("/auth/register/student", json=student_body())).status_code == 201


async def test_unique_indexes_exist_in_mongodb(api, db):
    async def uniq(coll):
        return {tuple(k for k, _ in v["key"]) for v in (await db[coll].index_information()).values() if v.get("unique")}
    assert {("email",), ("username",)} <= await uniq(C.USERS)
    assert ("registration_number",) in await uniq(C.STUDENT_PROFILES)
    assert ("employee_id",) in await uniq(C.FACULTY_PROFILES)
    assert ("token_hash",) in await uniq(C.REFRESH_TOKENS)


async def test_validator_rejects_bad_user_document(api, db):
    from pymongo.errors import WriteError
    with pytest.raises(WriteError):  # plaintext password / uppercase email blocked by $jsonSchema
        await db[C.USERS].insert_one({"_id": "x", "role": "admin", "full_name": "X", "email": "X@Y.PK", "username": "x",
                                      "department": "d", "password_hash": "plaintext", "email_verified": False,
                                      "token_version": 0, "status": "active"})
