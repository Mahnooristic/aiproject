"""Authentication and profile business logic.

Security properties:
  * Passwords: Argon2id. Unknown accounts still run a dummy verification (no timing oracle).
  * Access tokens: short-lived HS256 JWTs carrying (user id, role, token_version).
    Changing or resetting the password bumps token_version, invalidating all access tokens.
  * Refresh tokens: opaque, stored as SHA-256, rotated on every use. Re-using a rotated token
    revokes its whole family (stolen-token detection). "Remember me" = 30 days, otherwise 24 h.
  * One-time codes (verification / reset): 6 digits, HMAC-peppered, expiring, attempt-limited,
    single use, one active code per account.
  * No account enumeration: forgot-password / resend-verification answer the same way for
    unknown emails, and login uses one generic error.
  * Registration and account deletion are atomic (MongoDB transaction when the server supports it).
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Optional

from pymongo import ReturnDocument

from database import C, DuplicateDocument, Repository, run_in_transaction, supports_transactions
from database.indexes import PERSONAL_COLLECTIONS

from ...core import clock
from ...core.config import Settings
from ...core.email import send_email
from ...core.errors import AppError, ConflictError, UnauthorizedError
from ...core.security import (
    codes_equal, create_access_token, hash_code, hash_password, new_code, new_refresh_token,
    password_needs_rehash, sha256, verify_password,
)
from ..auth.models import FacultyProfileDoc, OneTimeCodeDoc, RefreshTokenDoc, StudentProfileDoc, UserDoc
from .schemas import CUI_REG_NO_RE, QuickStartIn, FacultyOut, FacultyRegisterIn, StudentOut, StudentRegisterIn, TokensOut, UserOut, check_password

log = logging.getLogger("smart_timetable.auth")


def users_repo() -> Repository[UserDoc]:
    return Repository(C.USERS, UserDoc)


def students_repo() -> Repository[StudentProfileDoc]:
    return Repository(C.STUDENT_PROFILES, StudentProfileDoc)


def faculty_repo() -> Repository[FacultyProfileDoc]:
    return Repository(C.FACULTY_PROFILES, FacultyProfileDoc)


def refresh_repo() -> Repository[RefreshTokenDoc]:
    return Repository(C.REFRESH_TOKENS, RefreshTokenDoc)


class InvalidCredentials(UnauthorizedError):
    code = "invalid_credentials"


class CodeError(AppError):
    status_code = 400


async def _atomic(fn) -> Any:
    """Run fn(session) in a transaction when supported; on a standalone server fn(None)."""
    if await supports_transactions():
        return await run_in_transaction(fn)
    return await fn(None)


# ------------------------------------------------------------------ views

async def user_view(user: UserDoc) -> UserOut:
    out = UserOut(id=user.id, role=user.role, full_name=user.full_name, email=user.email, username=user.username,
                  department=user.department, email_verified=user.email_verified, created_at=user.created_at)
    if user.role == "student":
        p = (await students_repo().find(scope={"user_id": user.id}, limit=1) or [None])[0]
        if p:
            out.student = StudentOut(registration_number=p.registration_number, program=p.program, batch=p.batch,
                                     section=p.section, terms_version=p.terms_version, terms_accepted_at=p.terms_accepted_at)
    else:
        p = (await faculty_repo().find(scope={"user_id": user.id}, limit=1) or [None])[0]
        if p:
            out.faculty = FacultyOut(employee_id=p.employee_id)
    return out


# ------------------------------------------------------------------ registration

def _check_domain(s: Settings, email: str) -> None:
    if s.allowed_email_domains:
        dom = email.rsplit("@", 1)[-1]
        if not any(dom == d or dom.endswith("." + d) for d in s.allowed_email_domains):
            raise AppError("please register with your university email address", code="email_domain_not_allowed",
                           status_code=422, details=[{"field": "email", "message": "domain not allowed"}])


_DUP_FIELD = {"email": "email", "username": "username", "registration_number": "registration number",
              "employee_id": "employee ID"}


async def register(s: Settings, data: StudentRegisterIn | FacultyRegisterIn, tasks: Optional[Any] = None) -> UserDoc:
    _check_domain(s, data.email)
    role = "student" if isinstance(data, StudentRegisterIn) else "faculty"
    now = clock.utcnow()
    user = UserDoc(role=role, full_name=data.full_name, email=data.email, username=data.username,
                   department=data.department, password_hash=hash_password(data.password),
                   created_at=now, updated_at=now)
    if role == "student":
        profile: Any = StudentProfileDoc(user_id=user.id, registration_number=data.registration_number,
                                         program=data.program, batch=data.batch, section=data.section,
                                         terms_version=s.terms_version, terms_accepted_at=now)
        prepo: Repository = students_repo()
    else:
        profile = FacultyProfileDoc(user_id=user.id, employee_id=data.employee_id)
        prepo = faculty_repo()

    async def create(session):
        await users_repo().insert(user, session=session)
        try:
            await prepo.insert(profile, session=session)
        except DuplicateDocument:
            if session is None:  # standalone server: compensate manually
                await users_repo().delete(user.id)
            raise

    try:
        await _atomic(create)
    except DuplicateDocument as e:
        field = next((f for f in e.fields if f in _DUP_FIELD), None)
        label = _DUP_FIELD.get(field, "account")
        raise ConflictError(f"this {label} is already registered", code="already_registered",
                            details=[{"field": field, "message": f"{label} already registered"}])
    await send_verification_code(s, user, tasks)
    return user


# ------------------------------------------------------------------ quick start (no email, no password)

QUICK_DOMAIN = "@quick.invalid"  # reserved TLD: nothing can ever be delivered there


PIN_ATTEMPTS = 5
PIN_LOCK = timedelta(minutes=15)


def is_quick_account(user: UserDoc) -> bool:
    return user.email.endswith(QUICK_DOMAIN)


async def _check_pin(user: UserDoc, pin: str, *, field: str = "pin", name_ok: bool = True) -> None:
    """Verifies the PIN of a quick-start account. The attempt is counted before it is checked, so parallel guesses
    cannot slip through; after 5 wrong ones the account refuses sign-ins for 15 minutes (open sessions go on)."""
    now, col = clock.utcnow(), users_repo().col
    if user.pin_locked_until and clock.aware(user.pin_locked_until) <= now:  # the lock is over: start counting anew
        await col.update_one({"_id": user.id, "pin_locked_until": user.pin_locked_until},
                             {"$set": {"pin_failures": 0, "pin_locked_until": None}})
    doc = await col.find_one_and_update(
        {"_id": user.id, "pin_locked_until": None}, {"$inc": {"pin_failures": 1}}, return_document=ReturnDocument.AFTER)
    if doc is None or doc["pin_failures"] > PIN_ATTEMPTS:
        raise AppError("Too many wrong PINs. Try again in 15 minutes.", code="pin_locked", status_code=429)
    if verify_password(pin, doc["password_hash"]) and name_ok:
        await col.update_one({"_id": user.id}, {"$set": {"pin_failures": 0, "pin_locked_until": None}})
        return
    if doc["pin_failures"] >= PIN_ATTEMPTS:
        await col.update_one({"_id": user.id}, {"$set": {"pin_locked_until": now + PIN_LOCK}})
    raise AppError("The name or PIN does not match this roll number.", code="wrong_pin", status_code=400,
                   details=[{"field": field, "message": "does not match"}])


async def _set_pin(user: UserDoc, pin: str) -> UserDoc:
    """Stores a new PIN and ends every other session of the account."""
    now = clock.utcnow()
    doc = await users_repo().col.find_one_and_update(
        {"_id": user.id},
        {"$set": {"password_hash": hash_password(pin), "password_changed_at": now, "updated_at": now, "pin_set": True,
                  "pin_failures": 0, "pin_locked_until": None, "pin_reset_until": None}, "$inc": {"token_version": 1}},
        return_document=ReturnDocument.AFTER)
    await revoke_all_sessions(user.id, "pin_changed")
    return UserDoc.from_mongo(doc)


async def change_pin(s: Settings, user_id: str, current: str, new: str, user_agent: Optional[str]) -> TokensOut:
    user = await users_repo().get(user_id)
    if not is_quick_account(user) or not user.pin_set:
        raise AppError("this account does not use a PIN", code="no_pin", status_code=409)
    await _check_pin(user, current, field="current_pin")
    return await issue_tokens(s, await _set_pin(user, new), remember=True, user_agent=user_agent)


async def allow_pin_reset(registration_number: str, hours: int = 24) -> bool:
    """For an administrator who has checked the student's identity (backend/scripts/reset_pin.py): the next quick
    start with the right name within `hours` chooses a new PIN. False when there is no such account."""
    found = await students_repo().col.find_one({"registration_number": registration_number.strip().upper()})
    user = await users_repo().get(found["user_id"]) if found else None
    if user is None or not is_quick_account(user):
        return False
    await users_repo().update(user.id, {"pin_reset_until": clock.utcnow() + timedelta(hours=hours)})
    return True


async def quick_start(s: Settings, data: QuickStartIn, user_agent: Optional[str]) -> TokensOut:
    """Creates the student's account with the PIN they chose, or signs back in when registration number, name AND
    PIN match an account made this way. Email/password accounts can never be opened through here."""
    reg = data.registration_number
    found = await students_repo().col.find_one({"registration_number": reg})
    if found:
        user = await users_repo().get(found["user_id"])
        if user is None or user.status != "active" or not is_quick_account(user):
            raise ConflictError(f"{reg} is already registered; log in with your email account", code="already_registered",
                                details=[{"field": "roll_number", "message": "already registered"}])
        name_ok = user.full_name.casefold() == data.full_name.casefold()
        if user.pin_reset_until and clock.aware(user.pin_reset_until) > clock.utcnow() and name_ok:
            user = await _set_pin(user, data.pin)
        elif not user.pin_set:  # made before PINs existed: anyone could claim it, so an administrator must allow it
            raise ConflictError(f"{reg} was registered before PINs were introduced. Ask the administrator to reset "
                                "its PIN.", code="pin_reset_required",
                                details=[{"field": "roll_number", "message": "PIN reset required"}])
        else:
            await _check_pin(user, data.pin, name_ok=name_ok)
        await students_repo().update(found["_id"], {"section": data.section}, scope={"user_id": user.id})
        return await issue_tokens(s, user, remember=True, user_agent=user_agent)

    now = clock.utcnow()
    key = sha256(new_refresh_token()[0])[:20]
    department = {"BCS": "Computer Science", "BSE": "Software Engineering"}.get(data.program, data.program)
    user = UserDoc(role="student", full_name=data.full_name, email=key + QUICK_DOMAIN, username="q_" + key,
                   department=department, password_hash=hash_password(data.pin), pin_set=True,
                   email_verified=True, email_verified_at=now, created_at=now, updated_at=now)
    profile = StudentProfileDoc(user_id=user.id, registration_number=reg, program=data.program, batch=data.batch,
                                section=data.section, terms_version=s.terms_version, terms_accepted_at=now)

    async def create(session):
        await users_repo().insert(user, session=session)
        try:
            await students_repo().insert(profile, session=session)
        except DuplicateDocument:
            if session is None:
                await users_repo().delete(user.id)
            raise

    try:
        await _atomic(create)
    except DuplicateDocument:
        raise ConflictError(f"{reg} is already registered", code="already_registered")
    return await issue_tokens(s, user, remember=True, user_agent=user_agent)


# ------------------------------------------------------------------ one-time codes

async def _issue_code(s: Settings, collection: str, purpose: str, user: UserDoc, ttl_minutes: int) -> str:
    code = new_code()
    doc = OneTimeCodeDoc(user_id=user.id, code_hash=hash_code(s, purpose, user.id, code),
                         expires_at=clock.utcnow() + timedelta(minutes=ttl_minutes))
    # Upsert keyed by user: a new code replaces the previous one (only one active code per account).
    # _id is immutable, so it is only written when the document is first created; every other field
    # (hash, expiry, attempts=0) is overwritten. (A replace_one with a fresh _id failed on the 2nd code.)
    fields = doc.to_mongo()
    new_id = fields.pop("_id")
    await Repository(collection, OneTimeCodeDoc).col.update_one(
        {"user_id": user.id}, {"$set": fields, "$setOnInsert": {"_id": new_id}}, upsert=True)
    return code


async def _consume_code(s: Settings, collection: str, purpose: str, user: Optional[UserDoc], code: str) -> None:
    """Validates and consumes a code. Attempts are counted atomically before comparing."""
    generic = CodeError("the code is invalid or has expired", code="invalid_code")
    if user is None:
        raise generic
    col = Repository(collection, OneTimeCodeDoc).col
    doc = await col.find_one_and_update({"user_id": user.id}, {"$inc": {"attempts": 1}},
                                        return_document=ReturnDocument.AFTER)
    if doc is None:
        raise generic
    if clock.aware(doc["expires_at"]) <= clock.utcnow():
        await col.delete_one({"_id": doc["_id"]})
        raise CodeError("the code has expired; request a new one", code="code_expired")
    if doc["attempts"] > s.code_max_attempts:
        await col.delete_one({"_id": doc["_id"]})
        raise CodeError("too many wrong attempts; request a new code", code="too_many_attempts", status_code=429)
    if not codes_equal(doc["code_hash"], hash_code(s, purpose, user.id, code)):
        raise generic
    # Single use: only the request that deletes it succeeds.
    if (await col.delete_one({"_id": doc["_id"], "code_hash": doc["code_hash"]})).deleted_count != 1:
        raise generic


async def deliver_email(s: Settings, to: str, subject: str, body: str, *, kind: str, code: str) -> bool:
    """Sends an email and never raises: a mail outage must not fail registration or leak (via a 500 or
    a timing difference) whether an address has an account. The user can request a new code later."""
    try:
        await send_email(s, to, subject, body, kind=kind, code=code)
        return True
    except Exception:  # noqa: BLE001 - any transport failure (SMTP refused, timeout, disk) is logged
        log.exception("email delivery failed kind=%s", kind)
        return False


async def _dispatch(s: Settings, tasks: Optional[Any], *args, **kwargs) -> None:
    """Runs delivery after the response when FastAPI BackgroundTasks are supplied, else inline."""
    if tasks is not None:
        tasks.add_task(deliver_email, s, *args, **kwargs)
    else:
        await deliver_email(s, *args, **kwargs)


async def send_verification_code(s: Settings, user: UserDoc, tasks: Optional[Any] = None) -> None:
    code = await _issue_code(s, C.VERIFICATION_TOKENS, "verify", user, s.verification_code_ttl_minutes)
    await _dispatch(s, tasks, user.email, "Verify your Smart Timetable AI account",
                    f"Hello {user.full_name},\n\nYour verification code is: {code}\n\n"
                    f"It expires in {s.verification_code_ttl_minutes} minutes. If you did not create an account, "
                    "ignore this email.\n", kind="verify", code=code)


async def find_user_by_email(email: str) -> Optional[UserDoc]:
    found = await users_repo().find({"email": email.lower(), "status": "active"}, limit=1)
    return found[0] if found else None


async def verify_email(s: Settings, email: str, code: str) -> None:
    """Unauthenticated endpoint: it returns no account data, and an already-verified (or unknown) address
    answers exactly like a wrong code, so the endpoint cannot be used to probe accounts."""
    user = await find_user_by_email(email)
    target = user if user is not None and not user.email_verified else None
    await _consume_code(s, C.VERIFICATION_TOKENS, "verify", target, code)
    await users_repo().update(user.id, {"email_verified": True, "email_verified_at": clock.utcnow()})


async def resend_verification(s: Settings, email: str, tasks: Optional[Any] = None) -> None:
    user = await find_user_by_email(email)
    if user and not user.email_verified:
        await send_verification_code(s, user, tasks)


async def forgot_password(s: Settings, email: str, tasks: Optional[Any] = None) -> None:
    user = await find_user_by_email(email)
    if user:
        code = await _issue_code(s, C.PASSWORD_RESET_TOKENS, "reset", user, s.reset_code_ttl_minutes)
        await _dispatch(s, tasks, user.email, "Reset your Smart Timetable AI password",
                        f"Your password reset code is: {code}\n\nIt expires in {s.reset_code_ttl_minutes} minutes. "
                        "If you did not request this, you can ignore this email; your password is unchanged.\n",
                        kind="reset", code=code)


def _enforce_password_policy(user: UserDoc, password: str, field: str) -> None:
    """Applies the full policy, including 'must not contain your username / email name', which the
    request schema cannot check on its own because it does not know whose account it is."""
    try:
        check_password(password, username=user.username, email=user.email)
    except ValueError as e:
        raise AppError(str(e), code="validation_error", status_code=422,
                       details=[{"field": field, "message": str(e), "type": "password_policy"}])


async def reset_password(s: Settings, email: str, code: str, new_password: str) -> None:
    user = await find_user_by_email(email)
    if user is not None:
        # Checked before the code is consumed, so a policy rejection does not burn the user's code.
        # Unknown emails skip this and fail below with the same generic invalid_code (no enumeration).
        _enforce_password_policy(user, new_password, "new_password")
    await _consume_code(s, C.PASSWORD_RESET_TOKENS, "reset", user, code)
    now = clock.utcnow()
    # Proving access to the inbox also verifies the email address.
    await users_repo().col.update_one({"_id": user.id}, {
        "$set": {"password_hash": hash_password(new_password), "password_changed_at": now, "updated_at": now,
                 "email_verified": True, "email_verified_at": user.email_verified_at or now},
        "$inc": {"token_version": 1},
    })
    await revoke_all_sessions(user.id, "password_reset")


# ------------------------------------------------------------------ sessions

async def issue_tokens(s: Settings, user: UserDoc, *, remember: bool, family_id: Optional[str] = None,
                       user_agent: Optional[str] = None) -> TokensOut:
    access, ttl = create_access_token(s, user.id, user.role, user.token_version)
    token, token_hash = new_refresh_token()
    lifetime = timedelta(days=s.refresh_ttl_days_remember) if remember else timedelta(hours=s.refresh_ttl_hours_session)
    now = clock.utcnow()
    rt = RefreshTokenDoc(user_id=user.id, token_hash=token_hash, family_id=family_id or sha256(token)[:32],
                         remember=remember, expires_at=now + lifetime, created_at=now, updated_at=now,
                         user_agent=(user_agent or "")[:300] or None)
    await refresh_repo().insert(rt)
    return TokensOut(access_token=access, expires_in=ttl, refresh_token=token, refresh_expires_at=rt.expires_at,
                     remember_me=remember, user=await user_view(user))


async def login(s: Settings, identifier: str, password: str, remember: bool, user_agent: Optional[str]) -> TokensOut:
    ident = identifier.strip().lower()
    q = {"email": ident} if "@" in ident else {"username": ident}
    found = await users_repo().find({**q, "status": "active"}, limit=1)
    user = found[0] if found and not is_quick_account(found[0]) else None  # those sign in with quick start only
    if not verify_password(password, user.password_hash if user else None) or user is None:
        raise InvalidCredentials("invalid username/email or password")
    changes: dict = {"last_login_at": clock.utcnow()}
    if password_needs_rehash(user.password_hash):
        changes["password_hash"] = hash_password(password)
    user = await users_repo().update(user.id, changes)
    return await issue_tokens(s, user, remember=remember, user_agent=user_agent)


async def refresh(s: Settings, token: str, user_agent: Optional[str]) -> TokensOut:
    repo = refresh_repo()
    found = await repo.find({"token_hash": sha256(token)}, limit=1)
    rec = found[0] if found else None
    if rec is None:
        raise UnauthorizedError("invalid refresh token", code="invalid_refresh_token")
    if rec.revoked_at is not None:
        raise UnauthorizedError("this session has ended; please log in again", code="session_revoked")
    if clock.aware(rec.expires_at) <= clock.utcnow():
        raise UnauthorizedError("session expired; please log in again", code="refresh_token_expired")
    # Atomically claim the token. If it was already used, someone is replaying it: revoke the family.
    claimed = await repo.col.find_one_and_update({"_id": rec.id, "used_at": None, "revoked_at": None},
                                                 {"$set": {"used_at": clock.utcnow()}})
    if claimed is None:
        await repo.col.update_many({"user_id": rec.user_id, "family_id": rec.family_id, "revoked_at": None},
                                   {"$set": {"revoked_at": clock.utcnow(), "revoked_reason": "reuse_detected"}})
        raise UnauthorizedError("refresh token reuse detected; all sessions on that device were ended",
                                code="refresh_token_reused")
    user = await users_repo().get(rec.user_id)
    if user is None or user.status != "active":
        raise UnauthorizedError("account not found", code="invalid_refresh_token")
    tokens = await issue_tokens(s, user, remember=rec.remember, family_id=rec.family_id, user_agent=user_agent)
    await repo.col.update_one({"_id": rec.id}, {"$set": {"replaced_by": sha256(tokens.refresh_token)}})
    return tokens


async def logout(token: str, all_devices: bool) -> None:
    found = await refresh_repo().find({"token_hash": sha256(token)}, limit=1)
    if not found:
        return  # idempotent
    rec = found[0]
    q = {"user_id": rec.user_id, "revoked_at": None}
    if not all_devices:
        q["family_id"] = rec.family_id
    await refresh_repo().col.update_many(q, {"$set": {"revoked_at": clock.utcnow(), "revoked_reason": "logout"}})


async def revoke_all_sessions(user_id: str, reason: str) -> int:
    res = await refresh_repo().col.update_many({"user_id": user_id, "revoked_at": None},
                                               {"$set": {"revoked_at": clock.utcnow(), "revoked_reason": reason}})
    return res.modified_count


# ------------------------------------------------------------------ profile

async def update_profile(user_id: str, role: str, changes: dict) -> UserDoc:
    student_fields = {k: changes.pop(k) for k in ("program", "batch", "section") if k in changes}
    if student_fields and role != "student":
        raise AppError("program, batch and section only apply to student accounts", code="wrong_role",
                       status_code=422, details=[{"field": k, "message": "students only"} for k in student_fields])
    if "section" in student_fields and student_fields["section"] == "":
        student_fields["section"] = None
    prof = None
    if student_fields:
        prof = (await students_repo().find(scope={"user_id": user_id}, limit=1))[0]
        # Same rule as registration: a CUI registration number encodes batch and program
        # (SP25-BCS-001 -> SP25, BCS), and the registration number itself cannot be edited.
        m = CUI_REG_NO_RE.match(prof.registration_number)
        batch = student_fields.get("batch", prof.batch)
        program = student_fields.get("program", prof.program)
        if m and (m.group(1) != batch or m.group(2) != program):
            bad = [f for f in ("batch", "program") if f in student_fields]
            msg = (f"registration number {prof.registration_number} requires batch {m.group(1)} "
                   f"and program {m.group(2)}")
            raise AppError(msg, code="validation_error", status_code=422,
                           details=[{"field": f, "message": msg, "type": "registration_mismatch"} for f in bad])
    if changes:
        await users_repo().update(user_id, changes)
    if student_fields:
        await students_repo().update(prof.id, student_fields, scope={"user_id": user_id})
    return await users_repo().get(user_id)


async def change_password(s: Settings, user_id: str, current: str, new: str, remember: bool,
                          user_agent: Optional[str]) -> TokensOut:
    user = await users_repo().get(user_id)
    if is_quick_account(user):
        raise AppError("this account uses a PIN, not a password", code="no_password", status_code=409)
    if not verify_password(current, user.password_hash):
        raise AppError("current password is incorrect", code="invalid_password", status_code=400,
                       details=[{"field": "current_password", "message": "incorrect"}])
    _enforce_password_policy(user, new, "new_password")
    now = clock.utcnow()
    user = UserDoc.from_mongo(await users_repo().col.find_one_and_update(
        {"_id": user_id},
        {"$set": {"password_hash": hash_password(new), "password_changed_at": now, "updated_at": now},
         "$inc": {"token_version": 1}},
        return_document=ReturnDocument.AFTER))
    await revoke_all_sessions(user_id, "password_changed")
    return await issue_tokens(s, user, remember=remember, user_agent=user_agent)  # keep THIS device signed in


async def delete_account(user_id: str, password: str) -> dict[str, int]:
    user = await users_repo().get(user_id)
    if is_quick_account(user):
        if user.pin_set:
            await _check_pin(user, password, field="password")
    elif not verify_password(password, user.password_hash):
        raise AppError("password is incorrect", code="invalid_password", status_code=400,
                       details=[{"field": "password", "message": "incorrect"}])
    from database import get_db

    async def wipe(session):
        db = get_db()
        counts = {}
        from ..uploads.service import extraction_ids_of

        linked = await extraction_ids_of(db, user_id, session=session)
        for coll in PERSONAL_COLLECTIONS:
            counts[coll] = (await db[coll].delete_many({"user_id": user_id}, session=session)).deleted_count
        from ..uploads.service import purge_user  # stored file content (GridFS) of the user's uploads
        counts["upload_files"] = await purge_user(db, user_id, session=session)
        # shared extraction results that only this user's uploads referenced (content derived from their files)
        from ..uploads.extraction import release_unreferenced

        counts["extracted_timetables"] = await release_unreferenced(linked, session=session)
        counts[C.USERS] = (await db[C.USERS].delete_one({"_id": user_id}, session=session)).deleted_count
        return counts

    return await _atomic(wipe)
