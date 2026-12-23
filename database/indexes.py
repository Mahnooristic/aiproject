"""Collection names and index registry.

All collections from the master prompt are named here so later phases share one
vocabulary. Each phase registers its collections' indexes and validators in `INDEXES` / `VALIDATORS`
(Phase 01: system_checks; Phase 02: users, profiles and token collections).
"""
from __future__ import annotations

import logging
from typing import Any

from pymongo import ASCENDING, DESCENDING, IndexModel

log = logging.getLogger("database")


class C:
    USERS = "users"
    STUDENT_PROFILES = "student_profiles"
    FACULTY_PROFILES = "faculty_profiles"
    UPLOADS = "uploads"
    EXTRACTED_TIMETABLES = "extracted_timetables"
    TIMETABLE_VERSIONS = "timetable_versions"
    USER_TIMETABLES = "user_timetables"
    LECTURES = "lectures"
    FACULTY_ALIASES = "faculty_aliases"
    NOTIFICATION_RECORDS = "notification_records"
    DEVICE_TOKENS = "device_tokens"
    REFRESH_TOKENS = "refresh_tokens"
    PASSWORD_RESET_TOKENS = "password_reset_tokens"
    VERIFICATION_TOKENS = "verification_tokens"
    SYSTEM_CHECKS = "system_checks"
    REMINDERS = "reminders"  # Phase 07: per-user class reminders; Phase 09: delivered by the phone (local alarms)
    DASHBOARDS = "dashboards"  # Phase 07: per-user dashboard state, _id = user id
    REMINDER_PREFERENCES = "reminder_preferences"  # Phase 09: per-user reminder settings, _id = user id


UPLOAD_FILES = "upload_files.files"  # GridFS bucket `upload_files` (content of uploads)

INDEXES: dict[str, list[IndexModel]] = {
    C.SYSTEM_CHECKS: [
        IndexModel([("check_key", ASCENDING)], unique=True),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0),
    ],
    # ---- Phase 02: authentication and profiles. Identity fields are stored normalised
    # (email/username lower-case, registration number / employee id upper-case), so these
    # unique indexes are effectively case-insensitive.
    C.USERS: [
        IndexModel([("email", ASCENDING)], unique=True, name="uniq_email"),
        IndexModel([("username", ASCENDING)], unique=True, name="uniq_username"),
        IndexModel([("role", ASCENDING)], name="role"),
    ],
    C.STUDENT_PROFILES: [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user"),
        IndexModel([("registration_number", ASCENDING)], unique=True, name="uniq_registration_number"),
        IndexModel([("program", ASCENDING), ("batch", ASCENDING), ("section", ASCENDING)], name="program_batch_section"),
    ],
    C.FACULTY_PROFILES: [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user"),
        IndexModel([("employee_id", ASCENDING)], unique=True, name="uniq_employee_id"),
    ],
    C.REFRESH_TOKENS: [
        IndexModel([("token_hash", ASCENDING)], unique=True, name="uniq_token_hash"),
        IndexModel([("user_id", ASCENDING), ("family_id", ASCENDING)], name="user_family"),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl"),
    ],
    C.PASSWORD_RESET_TOKENS: [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user"),  # one active code per account
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl"),
    ],
    C.VERIFICATION_TOKENS: [
        IndexModel([("user_id", ASCENDING)], unique=True, name="uniq_user"),
        IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl"),
    ],
    # ---- Phase 03: shared files. dedupe_key = "<user_id>:<sha256>" exists only while an upload is
    # active, so the sparse unique index gives race-free per-user duplicate detection (never across users).
    C.UPLOADS: [
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_recent"),
        IndexModel([("dedupe_key", ASCENDING)], unique=True, sparse=True, name="uniq_active_file_per_user"),
        IndexModel([("status", ASCENDING), ("created_at", ASCENDING)], name="status_queue"),  # Phase 04 worker
        IndexModel([("extraction_id", ASCENDING)], sparse=True, name="extraction"),  # Phase 05: reference checks
    ],
    # ---- Phase 06: personal timetables. At most ONE active timetable per user (unique partial index).
    C.USER_TIMETABLES: [
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_recent"),
        IndexModel([("user_id", ASCENDING)], unique=True, partialFilterExpression={"status": "active"},
                   name="one_active_per_user"),
        IndexModel([("user_id", ASCENDING), ("status", ASCENDING)], name="user_status"),
    ],
    C.FACULTY_ALIASES: [
        IndexModel([("user_id", ASCENDING), ("alias_key", ASCENDING)], unique=True, name="uniq_user_alias"),
    ],
    # ---- Phase 07: version registry, lecture records, reminders, dashboard (all per user)
    C.TIMETABLE_VERSIONS: [
        IndexModel([("user_id", ASCENDING), ("upload_id", ASCENDING)], unique=True, name="uniq_user_upload"),
        IndexModel([("user_id", ASCENDING), ("uploaded_at", DESCENDING)], name="user_recent"),
        IndexModel([("user_id", ASCENDING), ("content_fingerprint", ASCENDING)], name="user_fingerprint"),
    ],
    C.LECTURES: [
        IndexModel([("user_id", ASCENDING), ("day", ASCENDING), ("start", ASCENDING)], name="user_day"),
        IndexModel([("timetable_id", ASCENDING)], name="timetable"),
    ],
    C.REMINDERS: [
        IndexModel([("user_id", ASCENDING), ("status", ASCENDING)], name="user_status"),
        IndexModel([("status", ASCENDING), ("next_fire_at", ASCENDING)], name="due"),  # for the future sender
        IndexModel([("user_id", ASCENDING), ("session_id", ASCENDING)], unique=True,
                   partialFilterExpression={"status": "scheduled"}, name="one_scheduled_per_class"),
    ],
    C.DASHBOARDS: [IndexModel([("user_id", ASCENDING)], unique=True, name="user")],
    C.REMINDER_PREFERENCES: [IndexModel([("user_id", ASCENDING)], unique=True, name="user")],
    # ---- Phase 05: extraction results, content-addressed (_id = "<sha256>:<engine version>")
    C.EXTRACTED_TIMETABLES: [
        IndexModel([("sha256", ASCENDING)], name="sha256"),
        IndexModel([("created_at", ASCENDING)], name="created"),
    ],
    UPLOAD_FILES: [  # GridFS files collection: owner lookups for account deletion
        IndexModel([("metadata.user_id", ASCENDING)], name="owner"),
    ],
}

_STR = {"bsonType": "string"}
_DATE = {"bsonType": "date"}
VALIDATORS: dict[str, dict] = {
    C.SYSTEM_CHECKS: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "check_key", "created_at"],
        "properties": {"check_key": _STR},
    }},
    C.USERS: {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "role", "full_name", "email", "username", "department", "password_hash",
                     "email_verified", "token_version", "status", "created_at", "updated_at"],
        "properties": {
            "role": {"enum": ["student", "faculty"]},
            "status": {"enum": ["active", "disabled"]},
            "email": {"bsonType": "string", "pattern": "^[^A-Z\\s@]+@[^A-Z\\s@]+$"},
            "username": {"bsonType": "string", "pattern": "^[a-z0-9_.]{3,32}$"},
            "password_hash": {"bsonType": "string", "pattern": "^\\$argon2id\\$"},
            "email_verified": {"bsonType": "bool"},
            "token_version": {"bsonType": ["int", "long"], "minimum": 0},
            "created_at": _DATE, "updated_at": _DATE,
        },
    }},
    C.STUDENT_PROFILES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "registration_number", "program", "batch", "created_at"],
        "properties": {
            "user_id": _STR, "registration_number": _STR, "program": _STR,
            "batch": {"bsonType": "string", "pattern": "^(FA|SP)[0-9]{2}$"},
            "section": {"bsonType": ["string", "null"]},
        },
    }},
    C.FACULTY_PROFILES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "employee_id", "created_at"],
        "properties": {"user_id": _STR, "employee_id": _STR},
    }},
    C.REFRESH_TOKENS: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "token_hash", "family_id", "expires_at", "created_at"],
        "properties": {"token_hash": {"bsonType": "string", "minLength": 64, "maxLength": 64}, "expires_at": _DATE},
    }},
    C.PASSWORD_RESET_TOKENS: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "code_hash", "expires_at", "attempts"],
        "properties": {"attempts": {"bsonType": ["int", "long"], "minimum": 0}, "expires_at": _DATE},
    }},
    C.VERIFICATION_TOKENS: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "code_hash", "expires_at", "attempts"],
        "properties": {"attempts": {"bsonType": ["int", "long"], "minimum": 0}, "expires_at": _DATE},
    }},
    C.UPLOADS: {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "role", "original_filename", "file_type", "mime_type", "size_bytes", "sha256",
                     "storage", "status", "status_updated_at", "source", "created_at"],
        "properties": {
            "user_id": _STR,
            "role": {"enum": ["student", "faculty"]},
            "original_filename": {"bsonType": "string", "minLength": 1, "maxLength": 160},
            "file_type": {"enum": ["pdf", "xls", "xlsx", "csv", "jpeg", "png"]},
            "size_bytes": {"bsonType": ["int", "long"], "minimum": 1},
            "sha256": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "storage": {"enum": ["gridfs"]},
            "gridfs_id": {"bsonType": ["string", "null"]},
            "status": {"enum": ["received", "validating", "validated", "needs_review", "invalid", "failed",
                                "processing", "extracted", "cancelled"]},
            "validation": {"bsonType": ["object", "null"]},
            "validation_attempts": {"bsonType": ["int", "long"], "minimum": 0},
            "failed_stage": {"enum": ["validation", "extraction", None]},
            "extraction_id": {"bsonType": ["string", "null"]},
            "extraction": {"bsonType": ["object", "null"]},
            "source": {"enum": ["share", "open_with", "picker"]},
            "dedupe_key": {"bsonType": "string"},
            "status_updated_at": _DATE, "created_at": _DATE,
        },
    }},
    C.EXTRACTED_TIMETABLES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "sha256", "engine_version", "file_type", "result", "summary",
                                           "created_at"],
        "properties": {
            "_id": {"bsonType": "string", "pattern": "^[0-9a-f]{64}:.+$"},
            "sha256": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "engine_version": _STR, "file_type": _STR,
            "result": {"bsonType": "object", "required": ["sections", "document", "stats"]},
            "summary": {"bsonType": "object"}, "created_at": _DATE,
        },
    }},
    C.USER_TIMETABLES: {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "role", "status", "upload_id", "extraction_id", "days", "match", "sessions",
                     "created_at"],
        "properties": {
            "user_id": _STR, "upload_id": _STR, "extraction_id": _STR,
            "role": {"enum": ["student", "faculty"]},
            "status": {"enum": ["draft", "active", "archived", "superseded", "declined", "cancelled"]},
            "match": {"bsonType": "object", "required": ["kind", "keys"]},
            "sessions": {"bsonType": "array", "items": {
                "bsonType": "object", "required": ["id", "day", "start", "end", "subject", "class_type"],
                "properties": {"start": {"bsonType": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"},
                               "end": {"bsonType": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"}}}},
            "created_at": _DATE,
        },
    }},
    C.TIMETABLE_VERSIONS: {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "upload_id", "filename", "sha256", "validation_status", "decision", "created_at"],
        "properties": {
            "user_id": _STR, "upload_id": _STR, "filename": _STR,
            "sha256": {"bsonType": "string", "pattern": "^[0-9a-f]{64}$"},
            "decision": {"enum": ["pending", "activated", "kept_current", "cancelled", "archived"]},
            "detected": {"enum": ["first", "duplicate", "same_content", "new_version", "older_version",
                                  "different_semester", "unknown_version", "invalid"]},
        },
    }},
    C.LECTURES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "timetable_id", "day", "start", "end", "subject"],
        "properties": {"user_id": _STR, "timetable_id": _STR,
                       "start": {"bsonType": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"},
                       "end": {"bsonType": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"}},
    }},
    C.REMINDERS: {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "timetable_id", "session_id", "day", "remind_at", "status", "next_fire_at"],
        "properties": {"user_id": _STR, "status": {"enum": ["scheduled", "cancelled", "sent"]},
                       "remind_at": {"bsonType": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"},
                       "lead_minutes": {"bsonType": ["int", "long"], "minimum": 1}, "next_fire_at": _DATE},
    }},
    C.REMINDER_PREFERENCES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "enabled", "lead_minutes", "updated_at"],
        "properties": {"user_id": _STR, "enabled": {"bsonType": "bool"},
                       "lead_minutes": {"bsonType": ["int", "long"], "minimum": 1, "maximum": 120}},
    }},
    C.DASHBOARDS: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "active_timetable_id", "updated_at"],
        "properties": {"user_id": _STR, "active_timetable_id": _STR},
    }},
    C.FACULTY_ALIASES: {"$jsonSchema": {
        "bsonType": "object", "required": ["_id", "user_id", "alias_key", "label", "created_at"],
        "properties": {"user_id": _STR, "alias_key": _STR, "label": _STR},
    }},
}

# Collections that hold a user's personal data (deleted with the account). Later phases append theirs.
PERSONAL_COLLECTIONS: list[str] = [
    C.STUDENT_PROFILES, C.FACULTY_PROFILES, C.REFRESH_TOKENS, C.PASSWORD_RESET_TOKENS, C.VERIFICATION_TOKENS,
    C.UPLOADS,  # Phase 03; the GridFS content is removed by the uploads module (see auth.service.delete_account)
    C.USER_TIMETABLES, C.FACULTY_ALIASES,  # Phase 06
    C.TIMETABLE_VERSIONS, C.LECTURES, C.REMINDERS, C.DASHBOARDS,  # Phase 07
    C.REMINDER_PREFERENCES,  # Phase 09
]


async def ensure_schema(db: Any, *, apply_validators: bool = True) -> dict[str, int]:
    """Create collections (with validators) and indexes. Idempotent."""
    existing = set(await db.list_collection_names())
    if apply_validators:
        for name, validator in VALIDATORS.items():
            if name not in existing:
                await db.create_collection(name, validator=validator, validationLevel="strict")
            else:
                try:
                    await db.command({"collMod": name, "validator": validator, "validationLevel": "strict"})
                except Exception as e:  # Atlas users with only readWrite cannot run collMod
                    log.warning("validator for %s not updated (%s); grant dbAdmin to apply it", name, e)
    created = {}
    for name, idx in INDEXES.items():
        created[name] = len(await db[name].create_indexes(idx))
    return created
