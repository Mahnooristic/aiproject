"""Personal timetable use cases (Phase 06). Every function takes the authenticated user's id and every query is
scoped to it: there is no way to read, edit, confirm or cancel another user's timetable (404, as if absent).

Flow: match (read-only) -> draft (a personal copy of the matched sessions) -> version check against the
user's OWN active timetable -> review / edit -> Replace (atomic activation, see activation.py), Keep Current,
or Cancel. The active timetable, lectures, dashboard and reminders never change before the user confirms.
"""
from __future__ import annotations

import logging
from typing import Optional

from pymongo.errors import DuplicateKeyError

from ai_engine.extraction import ExtractionResult
from ai_engine.matching import MatchResult, faculty_sessions, match_faculty, match_student, student_sessions
from ai_engine.versioning import session_fingerprint
from database import C, Repository, get_db

from ...core import clock
from ...core.errors import AppError, NotFoundError
from ..auth.service import students_repo, users_repo
from ..uploads import extraction as shared
from ..uploads.processing import ensure_activatable
from ..uploads.service import get_upload
from . import activation, versions
from .models import FacultyAliasDoc, MatchRecord, SessionRecord, UserTimetableDoc

log = logging.getLogger("smart_timetable.timetables")


def repo() -> Repository[UserTimetableDoc]:
    return Repository(C.USER_TIMETABLES, UserTimetableDoc)


def aliases_repo() -> Repository[FacultyAliasDoc]:
    return Repository(C.FACULTY_ALIASES, FacultyAliasDoc)


async def _source(user_id: str, upload_id: str) -> tuple:
    """The user's OWN extracted upload and the shared result behind it."""
    upload = await get_upload(user_id, upload_id)  # 404 for another user's upload
    if upload.status != "extracted" or not upload.extraction_id:
        raise AppError(f"This timetable file has not been read yet (status: {upload.status}).", code="not_extracted",
                       status_code=409, details=[{"field": "upload_id", "message": upload.status}])
    result = await shared.find(upload.extraction_id)
    if result is None:
        raise AppError("The timetable read from this file is no longer available. Share the file again.",
                       code="extraction_missing", status_code=410)
    return upload, result


async def match(user_id: str, upload_id: str) -> tuple[MatchResult, ExtractionResult, object]:
    upload, result = await _source(user_id, upload_id)
    user = await users_repo().get(user_id)
    if user.role == "student":
        prof = await students_repo().col.find_one({"user_id": user_id})
        if prof is None:
            raise AppError("Complete your student profile first.", code="profile_incomplete", status_code=409)
        m = match_student(result, registration_number=prof["registration_number"], program=prof["program"],
                          batch=prof["batch"], section=prof.get("section"), department=user.department)
    else:
        known = [a.alias_key for a in await aliases_repo().find(scope={"user_id": user_id}, limit=50)]
        m = match_faculty(result, full_name=user.full_name, department=user.department, aliases=known)
    return m, result, upload


async def create_draft(user_id: str, upload_id: str, keys: Optional[list[str]]) -> UserTimetableDoc:
    m, result, upload = await match(user_id, upload_id)
    if m.status == "not_found":
        raise AppError(m.message, code="no_match", status_code=422)
    if keys is None:
        if m.status != "matched":
            raise AppError("Please choose from the offered options first.", code="confirmation_required",
                           status_code=409, details=[{"field": "keys", "message": "required"}])
        keys = [c.key for c in m.candidates] if m.kind == "faculty" else [m.selected]
    keys = list(dict.fromkeys(keys))
    if not keys or any(not m.allows(k) for k in keys):  # never anything the matcher did not offer
        raise AppError("You can only choose from the options offered for this timetable.", code="invalid_choice",
                       status_code=422, details=[{"field": "keys", "message": "not offered"}])
    if m.kind == "student" and len(keys) != 1:
        raise AppError("Choose exactly one class.", code="invalid_choice", status_code=422)
    sessions = student_sessions(result, keys[0]) if m.kind == "student" else faculty_sessions(result, keys)
    labels = [c.label for c in m.candidates if c.key in keys]
    now = clock.utcnow()
    meta = versions.meta_of_upload(upload)
    records = [SessionRecord(**s.model_dump(mode="json")) for s in sessions]
    doc = UserTimetableDoc(
        filename=upload.original_filename, sha256=upload.sha256, content_fingerprint=meta.content_fingerprint,
        personal_fingerprint=session_fingerprint([r.model_dump() for r in records]), uploaded_at=upload.created_at,
        user_id=user_id, role=m.kind, upload_id=upload.id, extraction_id=upload.extraction_id,
        semester=result.document.semester, version_label=result.document.version_label,
        version_number=result.document.version_number, document_date=result.document.document_date,
        institution=result.document.institution, days=list(result.days),
        match=MatchRecord(kind=m.kind, keys=keys, labels=labels, status=m.status, method=m.method,
                          chosen_by_user=m.status != "matched", query=m.query, evidence=m.evidence,
                          warnings=m.warnings),
        sessions=records, created_at=now, updated_at=now)
    doc.detection = versions.build_check(meta, await versions.active_of(user_id), draft=doc)["kind"]
    # one draft under review at a time: older drafts of THIS user are cancelled (active is untouched)
    await repo().col.update_many({"user_id": user_id, "status": "draft"},
                                 {"$set": {"status": "cancelled", "cancelled_at": now, "updated_at": now}})
    await repo().insert(doc)
    log.info("draft timetable %s for user %s: %d sessions (%s)", doc.id, user_id, len(sessions), ", ".join(labels))
    return doc


async def get(user_id: str, timetable_id: str) -> UserTimetableDoc:
    t = await repo().get(timetable_id, scope={"user_id": user_id})
    if t is None:
        raise NotFoundError("timetable not found")
    return t


async def active(user_id: str) -> UserTimetableDoc:
    docs = await repo().find({"status": "active"}, scope={"user_id": user_id}, limit=1)
    if not docs:
        raise NotFoundError("You have no active timetable yet. Share your university timetable to create one.",
                            code="no_active_timetable")
    return docs[0]


async def list_timetables(user_id: str, limit: int = 20) -> list[UserTimetableDoc]:
    return await repo().find(scope={"user_id": user_id}, sort=[("created_at", -1)], limit=limit)


def _draft_only(t: UserTimetableDoc, action: str) -> None:
    if t.status != "draft":
        raise AppError(f"Only a timetable under review can be {action} (this one is {t.status}).",
                       code="not_draft", status_code=409, details=[{"field": "status", "message": t.status}])


async def edit_session(user_id: str, timetable_id: str, session_id: str, changes: dict) -> UserTimetableDoc:
    t = await get(user_id, timetable_id)
    _draft_only(t, "edited")
    idx = next((i for i, s in enumerate(t.sessions) if s.id == session_id), None)
    if idx is None:
        raise NotFoundError("class not found in this timetable")
    s = t.sessions[idx].model_copy(deep=True)
    for field, value in changes.items():
        value = value.strip() or None if isinstance(value, str) else value
        if field == "subject" and not value:
            raise AppError("subject cannot be empty", code="validation_error", status_code=422)
        if getattr(s, field) == value:
            continue
        if field not in s.original:
            s.original[field] = getattr(s, field)
        if s.original.get(field) == value:  # edited back to the extracted value
            s.original.pop(field)
        setattr(s, field, value)
    t.sessions[idx] = s
    now = clock.utcnow()
    done = await repo().col.find_one_and_update(
        {"_id": t.id, "user_id": user_id, "status": "draft"},
        {"$set": {f"sessions.{idx}": s.model_dump(), "edited": any(x.original for x in t.sessions),
                  "updated_at": now}})
    if done is None:
        raise AppError("This timetable changed meanwhile. Reload it.", code="conflict", status_code=409)
    return await get(user_id, timetable_id)


async def cancel(user_id: str, timetable_id: str) -> UserTimetableDoc:
    t = await get(user_id, timetable_id)
    if t.status == "cancelled":
        return t
    _draft_only(t, "cancelled")
    now = clock.utcnow()
    await repo().col.update_one({"_id": t.id, "user_id": user_id, "status": "draft"},
                                {"$set": {"status": "cancelled", "cancelled_at": now, "updated_at": now}})
    await versions.note_decision(user_id, t.upload_id, "cancelled", t.id)
    return await get(user_id, timetable_id)


_REASON = {"first": "first", "new_version": "replaced", "different_semester": "semester_switch",
           "older_version": "older_restored", "unknown_version": "unknown_replaced"}


async def comparison(user_id: str, timetable_id: str) -> dict:
    """Version check of a draft against the user's CURRENT active timetable, with class differences."""
    t = await get(user_id, timetable_id)
    upload = await get_upload(user_id, t.upload_id)
    return versions.build_check(versions.meta_of_upload(upload), await versions.active_of(user_id), draft=t,
                                incoming_uploaded_at=upload.created_at)


async def confirm(user_id: str, timetable_id: str, *, switch_semester: bool = False, accept_older: bool = False,
                  accept_unknown: bool = False, tz: str = "Asia/Karachi") -> UserTimetableDoc:
    """"Replace Timetable": activates THIS user's draft atomically (activation.py). Nothing of any other user
    is read or written. A different semester, an older or an unknown version needs the matching flag; a
    duplicate or identical timetable is refused (nothing to replace)."""
    t = await get(user_id, timetable_id)
    _draft_only(t, "confirmed")
    ensure_activatable(await get_upload(user_id, t.upload_id))  # the Phase 04/05 gate, on the user's own upload
    check = await comparison(user_id, timetable_id)  # fresh: the active timetable may have changed since
    kind = check["kind"]
    if not check["replace_allowed"]:
        raise AppError(check["lines"][0], code="already_active", status_code=409,
                       details=[{"field": "version", "message": kind}])
    needed = {"switch_semester": switch_semester, "accept_older": accept_older, "accept_unknown": accept_unknown}
    missing = [k for k in check["requires"] if not needed.get(k)]
    if missing:
        code = {"switch_semester": "semester_switch_required", "accept_older": "older_version_confirmation_required",
                "accept_unknown": "unknown_version_confirmation_required"}[missing[0]]
        raise AppError(" ".join(check["lines"]), code=code, status_code=409,
                       details=[{"field": missing[0], "message": "required"}])
    try:
        await activation.activate(user_id, t, reason=_REASON.get(kind, "replaced"), tz=tz)
    except DuplicateKeyError:
        raise AppError("Another timetable was activated at the same moment. Reload and try again.",
                       code="conflict", status_code=409) from None
    if t.role == "faculty":  # the names this teacher confirmed are remembered for the next timetable
        for key, label in zip(t.match.keys, t.match.labels):
            await aliases_repo().col.update_one(
                {"user_id": user_id, "alias_key": key},
                {"$setOnInsert": FacultyAliasDoc(user_id=user_id, alias_key=key, label=label,
                                                 source_timetable_id=t.id).to_mongo()}, upsert=True)
    return await get(user_id, timetable_id)


async def keep_current(user_id: str, timetable_id: str) -> UserTimetableDoc:
    """"Keep Current": the user saw this version and keeps their active timetable (recorded in the registry)."""
    t = await get(user_id, timetable_id)
    if t.status == "declined":
        return t
    _draft_only(t, "declined")
    now = clock.utcnow()
    await repo().col.update_one({"_id": t.id, "user_id": user_id, "status": "draft"},
                                {"$set": {"status": "declined", "declined_at": now, "updated_at": now}})
    await versions.note_decision(user_id, t.upload_id, "kept_current", t.id)
    return await get(user_id, timetable_id)


async def history(user_id: str, limit: int = 30) -> list[UserTimetableDoc]:
    """The user's version history: every timetable that was active, plus declined versions, newest first."""
    return await repo().find({"status": {"$in": ["active", "archived", "superseded", "declined"]}},
                             scope={"user_id": user_id}, sort=[("created_at", -1)], limit=limit)


async def dashboard(user_id: str, today: str, tz: str = "Asia/Karachi") -> dict:
    from .schedule import next_class

    db = get_db()
    state = await db[C.DASHBOARDS].find_one({"_id": user_id, "user_id": user_id})
    week = [d async for d in db[C.LECTURES].find({"user_id": user_id})]
    lectures = sorted((d for d in week if d["day"] == today), key=lambda d: d["start"])
    from ..reminders.service import upcoming

    soon = await upcoming(user_id, clock.utcnow(), limit=1)
    nxt = soon[0] if soon else None
    pending = await repo().find({"status": "draft"}, scope={"user_id": user_id}, sort=[("created_at", -1)], limit=1)
    return {"state": state, "today": today, "lectures": lectures, "next_reminder": nxt,
            "next_class": next_class(week, clock.utcnow(), tz), "pending_draft": pending[0] if pending else None}


_PENDING_TITLES = {"new_version": "New Timetable Version Detected", "older_version": "Older timetable version shared",
                   "different_semester": "Different semester shared", "unknown_version": "Timetable shared"}


async def notifications(user_id: str, limit: int = 50) -> list[dict]:
    """The user's notification feed, built from their own records (nothing invented): upload results and
    version decisions from the registry, and the next class reminders."""
    db = get_db()
    items: list[dict] = []
    async for v in db[C.TIMETABLE_VERSIONS].find({"user_id": user_id}).sort("uploaded_at", -1).limit(limit):
        label = " ".join(x for x in (v.get("semester"), v.get("version_label")) if x) or v["filename"]
        at = v.get("decided_at") or v.get("updated_at") or v.get("uploaded_at")
        up = v["upload_id"]
        if v.get("validation_status") == "invalid":
            items.append({"id": f"invalid:{up}", "kind": "invalid_file", "title": "Invalid Timetable File",
                          "body": f"{v['filename']} cannot be used to generate your timetable.",
                          "at": v.get("uploaded_at") or at, "route": f"/invalid?upload={up}"})
        elif v.get("decision") == "activated":
            items.append({"id": f"activated:{up}", "kind": "activated", "title": "Timetable activated",
                          "body": f"Your timetable is now {label}.", "at": at, "route": "/timetable/week"})
        elif v.get("decision") == "kept_current":
            items.append({"id": f"kept:{up}", "kind": "kept_current", "title": "You kept your timetable",
                          "body": f"{label} was not used.", "at": at, "route": "/history"})
        elif v.get("decision") == "archived":
            items.append({"id": f"archived:{up}", "kind": "archived", "title": "Previous version archived",
                          "body": f"{label} is kept in your version history.", "at": at, "route": "/history"})
        elif (v.get("detected") in _PENDING_TITLES and v.get("validation_status") == "extracted"
              and v.get("decision") == "pending"):
            items.append({"id": f"version:{up}", "kind": "new_version", "title": _PENDING_TITLES[v["detected"]],
                          "body": f"{label} is waiting for your decision.", "at": at,
                          "route": f"/processing?upload={up}"})
    from ..reminders.service import upcoming

    for r in await upcoming(user_id, clock.utcnow(), limit=5):
        where = f", {r['room']}" if r.get("room") else ""
        items.append({"id": f"reminder:{r['_id']}", "kind": "reminder", "title": f"Class reminder: {r['subject']}",
                      "body": f"{r['class_day']} {r['class_start']}{where} (reminder at {r['remind_at']})",
                      "at": r["next_fire_at"], "upcoming": True, "route": "/timetable/week"})
    past = sorted((i for i in items if not i.get("upcoming")), key=lambda i: i["at"], reverse=True)
    return [i for i in items if i.get("upcoming")] + past


async def list_aliases(user_id: str) -> list[FacultyAliasDoc]:
    return await aliases_repo().find(scope={"user_id": user_id}, sort=[("created_at", 1)], limit=50)


async def delete_alias(user_id: str, alias_id: str) -> None:
    if not await aliases_repo().delete(alias_id, scope={"user_id": user_id}):
        raise NotFoundError("alias not found")
