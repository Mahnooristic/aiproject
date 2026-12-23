"""`extracted_timetables` collection (Phase 05): the structured result of the extraction engine.

One document per (file content, engine version): `_id = "<sha256>:<engine_version>"`. The same official
timetable shared by many students is extracted once and reused (a digital 80-page PDF takes about a second,
but an 80-page scan needs several minutes of OCR). Only users holding the identical bytes can reach a result,
through their own upload (`uploads.extraction_id`), so nothing is exposed across users.

Personal activation of a timetable stays per user (later phase); this collection holds no user data. A result
is deleted as soon as no upload references it any more (account deletion, cancelled upload), so the content
derived from a user's file is not retained after they remove it.
"""
from __future__ import annotations

from typing import Any, Optional

from ai_engine.extraction import ENGINE_VERSION, ExtractionResult
from ai_engine.versioning import content_fingerprint

from database import C, get_db

from ...core import clock


def key_for(sha256: str, engine_version: str = ENGINE_VERSION) -> str:
    return f"{sha256}:{engine_version}"


def col():
    return get_db()[C.EXTRACTED_TIMETABLES]


def summary(result: ExtractionResult) -> dict[str, Any]:
    """The small part stored on the upload and shown in progress / list screens."""
    st, d = result.stats, result.document
    return {
        "engine_version": result.engine_version, "sections": st.sections, "lectures": st.lectures, "labs": st.labs,
        "labs_consolidated": st.labs_consolidated, "extended": st.extended, "faculty": st.faculty, "rooms": st.rooms,
        "pages": st.pages, "pages_ocr": st.pages_ocr, "duration_ms": st.duration_ms,
        "validation_passed": result.validation.passed, "validation_errors": result.validation.errors,
        "validation_warnings": result.validation.warnings, "semester": d.semester, "version_label": d.version_label,
        "version_number": d.version_number, "institution": d.institution, "campus": d.campus,
        "document_date": d.document_date,
        "content_fingerprint": content_fingerprint(result.sections),  # Phase 07: same content, any file
        "section_ids": [s.section_id for s in result.sections][:500], "methods": result.methods,
        "warnings": result.warnings[:20],
        "confidence": round(min((s.confidence for s in result.sections), default=0.0), 3),
    }


async def find(key: str) -> Optional[ExtractionResult]:
    doc = await col().find_one({"_id": key})
    return ExtractionResult.model_validate(doc["result"]) if doc else None


async def store(key: str, sha256: str, result: ExtractionResult) -> None:
    """Idempotent: two uploads of the same file finishing together store one document."""
    now = clock.utcnow()
    await col().update_one({"_id": key}, {"$setOnInsert": {
        "sha256": sha256, "engine_version": result.engine_version, "file_type": result.file_type,
        "result": result.model_dump(mode="json"), "summary": summary(result), "created_at": now}}, upsert=True)


async def release_unreferenced(keys: list[str], *, session: Any = None) -> int:
    """Deletes the given results that no upload references any more. Returns how many were deleted."""
    db = get_db()
    gone = 0
    for key in {k for k in keys if k}:
        if await db[C.UPLOADS].count_documents({"extraction_id": key}, limit=1, session=session) == 0:
            gone += (await db[C.EXTRACTED_TIMETABLES].delete_one({"_id": key}, session=session)).deleted_count
    return gone
