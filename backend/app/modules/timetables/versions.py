"""Version registry (`timetable_versions`) and version checks (Phase 07).

One registry record per (user, upload): filename, university, semester, version label, document date, upload
time, file hash, content fingerprint, validation status, extraction reference and the user's decision.
Records are per user even when many users share the same file.

A check compares a new document with THE USER'S OWN active timetable: never with anyone else's.
"""
from __future__ import annotations

from typing import Optional

from ai_engine.versioning import Detection, VersionMeta, classify, differences, session_fingerprint

from database import C, get_db, new_id

from ...core import clock
from ..uploads.models import UploadDoc
from ..uploads.service import get_upload
from .models import UserTimetableDoc


def meta_of_upload(u: UploadDoc) -> VersionMeta:
    e = u.extraction or {}
    v = dict(u.validation or {})
    if v.get("version_source") == "filename":  # never decide versions from the filename
        v = {k: x for k, x in v.items() if k not in ("semester", "version_label", "version_number")}
    return VersionMeta(filename=u.original_filename, sha256=u.sha256, content_fingerprint=e.get("content_fingerprint"),
                       validation_status=u.status, institution=e.get("institution") or v.get("institution"),
                       semester=e.get("semester") or v.get("semester"),
                       version_label=e.get("version_label") or v.get("version_label"),
                       version_number=e.get("version_number") or v.get("version_number"),
                       document_date=e.get("document_date") or v.get("document_date"))


def meta_of_timetable(t: UserTimetableDoc) -> VersionMeta:
    return VersionMeta(filename=t.filename or "", sha256=t.sha256 or "", content_fingerprint=t.content_fingerprint,
                       validation_status="extracted", institution=t.institution, semester=t.semester,
                       version_label=t.version_label, version_number=t.version_number,
                       document_date=t.document_date)


def info(m: VersionMeta, *, uploaded_at=None, timetable_id: Optional[str] = None) -> dict:
    return {"filename": m.filename, "university": m.institution, "semester": m.semester,
            "version_label": m.version_label, "version_number": m.version_number,
            "document_date": m.document_date, "sha256": m.sha256, "content_fingerprint": m.content_fingerprint,
            "uploaded_at": uploaded_at, "timetable_id": timetable_id, "label": m.label()}


async def active_of(user_id: str, *, session=None) -> Optional[UserTimetableDoc]:
    doc = await get_db()[C.USER_TIMETABLES].find_one({"user_id": user_id, "status": "active"}, session=session)
    return UserTimetableDoc.from_mongo(doc) if doc else None


def build_check(incoming: VersionMeta, current: Optional[UserTimetableDoc], *, draft: Optional[UserTimetableDoc] = None,
                incoming_uploaded_at=None) -> dict:
    """The version-check payload: detection, both versions and (with a draft) the class differences."""
    det: Detection = classify(incoming, meta_of_timetable(current) if current else None)
    diff = None
    if (det.kind == "unknown_version" and draft is not None and current is not None
            and (incoming.semester, incoming.version_label) == (current.semester, current.version_label)
            and session_fingerprint([s.model_dump() for s in draft.sessions])
            == session_fingerprint([s.model_dump() for s in current.sessions])):
        # same label, the document differs elsewhere (e.g. an excerpt), but THIS user's classes are identical
        det = Detection("same_content", "No Changes For You",
                        [f"This document is also {current.version_label or 'the same version'} and your classes in it "
                         "are exactly the same as in your current timetable. Nothing needs to change."],
                        filename_differs=incoming.filename != current.filename, replace_allowed=False)
    if draft is not None and current is not None:
        diff = differences([s.model_dump() for s in current.sessions], [s.model_dump() for s in draft.sessions])
        if det.kind in ("new_version", "older_version", "unknown_version", "different_semester") and \
                diff["total_changes"] == 0:
            det.lines.append("None of your classes are different.")
    return {"kind": det.kind, "title": det.title, "lines": det.lines, "same_file": det.same_file,
            "filename_differs": det.filename_differs, "replace_allowed": det.replace_allowed,
            "requires": det.requires,
            "current": info(meta_of_timetable(current), uploaded_at=current.uploaded_at, timetable_id=current.id)
            if current else None,
            "incoming": info(incoming, uploaded_at=incoming_uploaded_at, timetable_id=draft.id if draft else None),
            "differences": diff,
            "actions": (["replace", "keep", "cancel"] if det.replace_allowed and current else
                        ["replace", "cancel"] if det.replace_allowed else ["keep", "cancel"])}


async def check_upload(user_id: str, upload_id: str) -> dict:
    u = await get_upload(user_id, upload_id)  # 404 for another user's upload
    return build_check(meta_of_upload(u), await active_of(user_id), incoming_uploaded_at=u.created_at)


async def record_upload(user_id: str, upload_id: str) -> None:
    """Upserts the registry record of a processed upload (called by the background job)."""
    doc = await get_db()[C.UPLOADS].find_one({"_id": upload_id, "user_id": user_id})
    if doc is None:
        return
    u = UploadDoc.from_mongo(doc)
    m = meta_of_upload(u)
    active = await active_of(user_id)
    detected = classify(m, meta_of_timetable(active) if active else None).kind
    now = clock.utcnow()
    await get_db()[C.TIMETABLE_VERSIONS].update_one(
        {"user_id": user_id, "upload_id": upload_id},
        {"$set": {"filename": m.filename, "university": m.institution, "campus": (u.extraction or {}).get("campus"),
                  "semester": m.semester, "version_label": m.version_label, "version_number": m.version_number,
                  "document_date": m.document_date, "uploaded_at": u.created_at, "sha256": m.sha256,
                  "content_fingerprint": m.content_fingerprint, "validation_status": u.status,
                  "validation_decision": (u.validation or {}).get("decision"), "extraction_id": u.extraction_id,
                  "detected": detected, "detected_against": active.id if active else None, "updated_at": now},
         "$setOnInsert": {"_id": new_id(), "user_id": user_id, "upload_id": upload_id, "decision": "pending",
                          "timetable_ids": [], "created_at": now}},
        upsert=True)


async def note_decision(user_id: str, upload_id: str, decision: str, timetable_id: str, *, session=None) -> None:
    """activated | kept_current | cancelled | archived: the registry follows the user's choices."""
    flt = {"user_id": user_id, "upload_id": upload_id}
    if decision in ("cancelled", "kept_current"):  # never hides that this upload's timetable is/was active
        flt["decision"] = {"$in": ["pending", "cancelled", "kept_current"]}
    await get_db()[C.TIMETABLE_VERSIONS].update_one(
        flt, {"$set": {"decision": decision, "decided_at": clock.utcnow()}, "$addToSet": {"timetable_ids": timetable_id}},
        session=session)


async def list_versions(user_id: str, limit: int = 50) -> list[dict]:
    cur = get_db()[C.TIMETABLE_VERSIONS].find({"user_id": user_id}).sort("uploaded_at", -1).limit(limit)
    return [d async for d in cur]
