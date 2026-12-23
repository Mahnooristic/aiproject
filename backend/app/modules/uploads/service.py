"""Upload use cases: store a shared file for its owner, list / read / cancel the owner's uploads."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from typing import Any, BinaryIO, Optional

from pymongo import ReturnDocument

from database import C, DuplicateDocument, Repository, new_id

from ...core import clock
from ...core.config import Settings
from ...core.errors import AppError, NotFoundError
from . import storage
from .models import CANCELLABLE, UploadDoc
from .validation import FileRejected, check_file, extension_of, sanitize_filename

log = logging.getLogger("smart_timetable.uploads")
_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def repo() -> Repository[UploadDoc]:
    return Repository(C.UPLOADS, UploadDoc)


def max_bytes(s: Settings) -> int:
    return s.max_upload_mb * 1024 * 1024


def _size(f: BinaryIO) -> int:
    f.seek(0, 2)
    n = f.tell()
    f.seek(0)
    return n


def _sha256(f: BinaryIO) -> str:
    h = hashlib.sha256()
    f.seek(0)
    for chunk in iter(lambda: f.read(1024 * 1024), b""):
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()


def clean_source_app(v: Optional[str]) -> Optional[str]:
    v = (v or "").strip()
    return v if v and len(v) <= 100 and _PACKAGE_RE.match(v) else None


async def create_upload(s: Settings, *, user_id: str, role: str, f: BinaryIO, filename: Optional[str],
                        declared_mime: Optional[str], source: str, source_app: Optional[str],
                        client_sha256: Optional[str]) -> tuple[UploadDoc, bool]:
    """Validates and stores one file. Returns (upload, duplicate). Rejected files are never stored."""
    size = await asyncio.to_thread(_size, f)
    if size > max_bytes(s):
        raise AppError(f"The file is larger than the {s.max_upload_mb} MB limit.", code="file_too_large",
                       status_code=413)
    name = sanitize_filename(filename)
    try:
        check = await asyncio.to_thread(check_file, f, size, filename=name, declared_mime=declared_mime)
    except FileRejected as e:
        raise AppError(e.message, code=e.code, status_code=e.status) from None
    if extension_of(name) not in {"pdf", "xls", "xlsx", "csv", "jpg", "jpeg", "png"}:
        name = sanitize_filename(f"{name}.{check.extension}")  # e.g. a WhatsApp image shared without extension
    digest = await asyncio.to_thread(_sha256, f)
    if client_sha256 is not None:
        if not _SHA_RE.match(client_sha256.strip().lower()):
            raise AppError("client_sha256 must be 64 hex characters", code="validation_error", status_code=422,
                           details=[{"field": "client_sha256", "message": "64 hex characters"}])
        if client_sha256.strip().lower() != digest:
            raise AppError("The file was damaged during transfer. Please try again.", code="integrity_mismatch",
                           status_code=400)

    dedupe_key = f"{user_id}:{digest}"
    existing = await repo().find({"dedupe_key": dedupe_key}, scope={"user_id": user_id}, limit=1)
    if existing:
        return existing[0], True

    now = clock.utcnow()
    now = now.replace(microsecond=now.microsecond // 1000 * 1000)  # BSON dates hold milliseconds
    upload = UploadDoc(user_id=user_id, role=role, original_filename=name, file_type=check.kind,
                       mime_type=check.mime_type, declared_mime=(declared_mime or None) and declared_mime[:100],
                       size_bytes=size, sha256=digest, gridfs_id=new_id(), status="received", status_updated_at=now,
                       source=source, source_app=clean_source_app(source_app), dedupe_key=dedupe_key,
                       created_at=now, updated_at=now)
    await storage.put(upload.gridfs_id, f, filename=f"{upload.id}.{check.extension}",
                      metadata={"user_id": user_id, "upload_id": upload.id, "sha256": digest,
                                "content_type": check.mime_type})
    try:
        await repo().insert(upload)
    except DuplicateDocument:
        # The same user uploaded the same file concurrently and the other request won the unique index.
        await storage.delete(upload.gridfs_id)
        winner = await repo().find({"dedupe_key": dedupe_key}, scope={"user_id": user_id}, limit=1)
        if winner:
            return winner[0], True
        raise
    except BaseException:
        await storage.delete(upload.gridfs_id)  # never leave content without its metadata
        raise
    log.info("upload stored id=%s type=%s size=%d", upload.id, upload.file_type, upload.size_bytes)
    return upload, False


async def get_upload(user_id: str, upload_id: str) -> UploadDoc:
    u = await repo().get(upload_id, scope={"user_id": user_id})
    if u is None:  # someone else's upload looks exactly like a missing one
        raise NotFoundError("upload not found", code="upload_not_found")
    return u


async def list_uploads(user_id: str, limit: int) -> list[UploadDoc]:
    return await repo().find(scope={"user_id": user_id}, sort=[("created_at", -1)], limit=limit)


async def cancel_upload(user_id: str, upload_id: str) -> UploadDoc:
    """Owner cancels before processing finished: status -> cancelled, stored content deleted
    (retention: a cancelled file is not kept). Idempotent."""
    u = await get_upload(user_id, upload_id)
    if u.status == "cancelled":
        return u
    if u.status not in CANCELLABLE:
        raise AppError(f"An upload that is already {u.status} cannot be cancelled.", code="not_cancellable",
                       status_code=409)
    now = clock.utcnow()
    col = repo().col
    doc = await col.find_one_and_update(
        {"_id": u.id, "user_id": user_id, "status": {"$in": list(CANCELLABLE)}},
        {"$set": {"status": "cancelled", "status_updated_at": now, "cancelled_at": now, "updated_at": now,
                  "gridfs_id": None, "extraction_id": None},
         "$unset": {"dedupe_key": ""}},
        return_document=ReturnDocument.AFTER)
    if doc is None:  # status changed concurrently
        return await cancel_upload(user_id, upload_id)
    if u.gridfs_id:
        await storage.delete(u.gridfs_id)
    if u.extraction_id:  # the result derived from this file is not kept unless another upload uses it
        from .extraction import release_unreferenced

        await release_unreferenced([u.extraction_id])
    return UploadDoc.from_mongo(doc)


async def preview(user_id: str, upload_id: str, section_id: Optional[str]):
    from .extraction import find
    from .schemas import PreviewOut

    u = await get_upload(user_id, upload_id)  # 404 for another user's upload
    if u.status != "extracted" or not u.extraction_id:
        raise AppError(f"The timetable has not been read from this file yet (status: {u.status}).",
                       code="not_extracted", status_code=409, details=[{"field": "status", "message": u.status}])
    result = await find(u.extraction_id)
    if result is None:
        raise AppError("The timetable read from this file is no longer available. Share the file again.",
                       code="extraction_missing", status_code=410)
    out = PreviewOut.of(u, result, section_id)
    if section_id is not None and out.section is None:
        raise NotFoundError("section not found in this timetable")
    return out


async def purge_user(db: Any, user_id: str, *, session: Any = None) -> int:
    return await storage.purge_user(db, user_id, session=session)


async def extraction_ids_of(db: Any, user_id: str, *, session: Any = None) -> list[str]:
    """Extraction results the user's uploads point to (released after the uploads are deleted)."""
    return [d["extraction_id"] async for d in db[C.UPLOADS].find(
        {"user_id": user_id, "extraction_id": {"$type": "string"}}, {"extraction_id": 1}, session=session)]
