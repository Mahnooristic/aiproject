"""Document validation (Phase 04) and timetable extraction (Phase 05) of uploads, as ONE background job.

Lifecycle:  received --claim--> validating --(10 validation steps)--> validated | needs_review | invalid
            validated --(same job)--> processing --(14 extraction modules)--> extracted
            on an internal error in either stage --> failed (retryable; `failed_stage` says which)

The API never waits for this: POST /uploads returns at once and the app polls GET /uploads/{id}
(validation_progress, then extraction_progress). On the Celery worker when CELERY_ENABLED.

Safety rules enforced here:
* Validation writes to ONE document only: the upload being validated, matched by `_id` AND the attempt it
  claimed. It never touches timetables, versions, reminders or another user's data, so an invalid document
  cannot replace or delete anything (tests snapshot the whole database to prove it).
* A result is stored only while the upload is still in the attempt that produced it: a cancel or a newer
  retry always wins over a late result.
* Only a confidently valid timetable can ever be activated: see `ensure_activatable`, the single gate the
  timetable phase must call. `needs_review` (uncertain) is never activated automatically.
* Extraction writes the shared, content-addressed `extracted_timetables` document and this upload only.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any, Optional

from pymongo import ReturnDocument

from ai_engine.classification import ENGINE_VERSION as CLASSIFIER_VERSION
from ai_engine.classification import STEPS, ValidationPipeline, ValidationReport
from ai_engine.extraction import MODULES, ExtractionFailed, ExtractionPipeline, ExtractionRefused

from ...core import clock
from ...core.config import Settings
from ...core.errors import AppError
from . import extraction, storage
from .models import REVALIDATABLE, UploadDoc
from .service import repo

log = logging.getLogger("smart_timetable.validation")
STALE_AFTER = timedelta(minutes=10)  # an unfinished upload this long past its time limit is considered abandoned
STATUS_FOR_DECISION = {"valid": "validated", "uncertain": "needs_review", "invalid": "invalid"}


def _ms(now):
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def _abandoned(now, s: Optional[Settings]) -> list[dict]:
    """Uploads whose job died with its process (restart, crash, lost queue message): the stage started longer ago
    than it may take. They can be claimed again; the attempt number makes a late result of the old run harmless."""
    validation = max(STALE_AFTER, timedelta(seconds=s.validation_timeout_seconds) + STALE_AFTER / 2) if s else STALE_AFTER
    extraction_ = timedelta(seconds=s.extraction_timeout_seconds if s else 3600) + STALE_AFTER / 2
    return [{"status": "validating", "validation_started_at": {"$lt": now - validation}},
            {"status": "processing", "extraction_started_at": {"$lt": now - extraction_}}]


async def claim(upload_id: str, *, user_id: Optional[str] = None, s: Optional[Settings] = None,
                only_abandoned: bool = False) -> Optional[UploadDoc]:
    """Atomically moves an upload to `validating` and returns it, or None when it is not in a state that may be
    (re)validated (another run owns it, it was cancelled, already validated, ...)."""
    now = _ms(clock.utcnow())
    match: dict[str, Any] = {"_id": upload_id, "gridfs_id": {"$ne": None}, "$or": _abandoned(now, s) + (
        [] if only_abandoned else [{"status": {"$in": list(REVALIDATABLE)}}])}
    if user_id is not None:
        match["user_id"] = user_id
    doc = await repo().col.find_one_and_update(
        match,
        {"$set": {"status": "validating", "status_updated_at": now, "updated_at": now, "validation_started_at": now,
                  "validation_finished_at": None, "validation": None, "validation_error": None, "failed_stage": None,
                  "validation_progress": {"step": 0, "total": len(STEPS), "key": None, "name": "Queued"},
                  "extraction_progress": None, "extraction_error": None, "extraction": None, "extraction_id": None,
                  "extraction_started_at": None, "extraction_finished_at": None},
         "$inc": {"validation_attempts": 1}},
        return_document=ReturnDocument.AFTER)
    return UploadDoc.from_mongo(doc) if doc else None


def _mine(upload: UploadDoc) -> dict:
    """Filter for writes of this run: the same upload, still validating, still this attempt."""
    return {"_id": upload.id, "user_id": upload.user_id, "status": "validating",
            "validation_attempts": upload.validation_attempts}


async def run(s: Settings, upload: UploadDoc) -> Optional[str]:
    """Runs the pipeline for a claimed upload and stores the result. Returns the final status, or None when
    the result was discarded because the upload was cancelled or re-claimed meanwhile. Afterwards the upload is
    recorded in the user's version registry (Phase 07); that bookkeeping never changes the job's outcome."""
    status = await _run_job(s, upload)
    if status is not None:
        try:
            from ..timetables.versions import record_upload

            await record_upload(upload.user_id, upload.id)
        except Exception:  # pragma: no cover - logged, the upload result stands
            log.exception("could not record version metadata of upload %s", upload.id)
    return status


async def _run_job(s: Settings, upload: UploadDoc) -> Optional[str]:
    col = repo().col
    started = time.monotonic()
    try:
        data = await storage.read_all(upload.gridfs_id, user_id=upload.user_id)
        if data is None:
            raise RuntimeError("stored file content is missing")
        pipeline = ValidationPipeline(data, upload.original_filename, upload.declared_mime, use_ocr=s.ocr_enabled)
        steps = pipeline.steps()
        for i in range(len(STEPS)):
            if time.monotonic() - started > s.validation_timeout_seconds:
                raise TimeoutError("validation took too long")
            step = await asyncio.to_thread(next, steps)  # CPU work (parsing, OCR) off the event loop
            progressed = await col.update_one(_mine(upload), {"$set": {"validation_progress": {
                "step": i + 1, "total": len(STEPS), "key": step.key, "name": step.name, "status": step.status}}})
            if progressed.matched_count == 0:
                log.info("validation of %s stopped: cancelled or superseded", upload.id)
                return None
        await asyncio.to_thread(lambda: next(steps, None))  # finishes the generator: builds the report
        report = pipeline.report
        status = STATUS_FOR_DECISION[report.decision]
        now = _ms(clock.utcnow())
        done = await col.find_one_and_update(_mine(upload), {"$set": {
            "status": status, "status_updated_at": now, "updated_at": now, "validation_finished_at": now,
            "validation": report.model_dump(mode="json"), "validation_error": None}})
        if done is None:
            log.info("validation result of %s discarded: cancelled or superseded", upload.id)
            return None
        log.info("upload %s validated: %s (%.2f) in %d ms", upload.id, report.decision, report.confidence,
                 report.duration_ms)
    except Exception as e:  # the validation itself failed: never a verdict on the document, always retryable
        log.exception("validation of upload %s failed", upload.id)
        now = _ms(clock.utcnow())
        message = ("Checking the file took too long. Please try again." if isinstance(e, TimeoutError)
                   else "The file could not be checked because of a server problem. Please try again.")
        failed = await col.find_one_and_update(_mine(upload), {"$set": {
            "status": "failed", "status_updated_at": now, "updated_at": now, "validation_finished_at": now,
            "validation_error": message, "failed_stage": "validation"}})
        return "failed" if failed else None
    if status != "validated" or not s.extraction_enabled:
        return status
    return await extract(s, upload, data, report)


def _extracting(upload: UploadDoc) -> dict:
    return {"_id": upload.id, "user_id": upload.user_id, "status": "processing",
            "validation_attempts": upload.validation_attempts}


async def extract(s: Settings, upload: UploadDoc, data: bytes, report: ValidationReport) -> Optional[str]:
    """Second stage of the job: validated -> processing -> extracted. Uses the stored result when the same
    content was already extracted by this engine version (another user, an earlier upload)."""
    col = repo().col
    now = _ms(clock.utcnow())
    total = len(MODULES)
    claimed = await col.find_one_and_update(
        {"_id": upload.id, "user_id": upload.user_id, "status": "validated",
         "validation_attempts": upload.validation_attempts},
        {"$set": {"status": "processing", "status_updated_at": now, "updated_at": now, "extraction_started_at": now,
                  "extraction_progress": {"step": 0, "total": total, "key": None, "name": "Queued"}}})
    if claimed is None:  # cancelled (or re-claimed) between the two stages
        return None
    key = extraction.key_for(upload.sha256)
    started = time.monotonic()
    try:
        result = await extraction.find(key)
        reused = result is not None
        if result is None:
            pipeline = ExtractionPipeline(data, upload.original_filename, upload.declared_mime, classification=report,
                                          use_ocr=s.ocr_enabled)
            steps = pipeline.steps()
            for i in range(total):
                if time.monotonic() - started > s.extraction_timeout_seconds:
                    raise TimeoutError("extraction took too long")
                step = await asyncio.to_thread(next, steps)
                moved = await col.update_one(_extracting(upload), {"$set": {"extraction_progress": {
                    "step": i + 1, "total": total, "key": step.key, "name": step.name, "status": step.status}}})
                if moved.matched_count == 0:
                    log.info("extraction of %s stopped: cancelled or superseded", upload.id)
                    return None
            await asyncio.to_thread(lambda: next(steps, None))
            result = pipeline.result
            result.source_sha256 = upload.sha256
            await extraction.store(key, upload.sha256, result)
        now = _ms(clock.utcnow())
        summary = {**extraction.summary(result), "reused": reused}
        done = await col.find_one_and_update(_extracting(upload), {"$set": {
            "status": "extracted", "status_updated_at": now, "updated_at": now, "extraction_finished_at": now,
            "extraction_id": key, "extraction": summary, "extraction_error": None,
            "extraction_progress": {"step": total, "total": total, "key": "json", "name": MODULES[-1][1]}}})
        if done is None:
            await extraction.release_unreferenced([key])
            return None
        log.info("upload %s extracted: %d sections, %d lectures%s", upload.id, summary["sections"],
                 summary["lectures"], " (stored result reused)" if reused else "")
        return "extracted"
    except Exception as e:
        log.exception("extraction of upload %s failed", upload.id)
        if isinstance(e, ExtractionFailed):
            message = ("The timetable grid could not be read from this file. Share the original timetable file "
                       f"(PDF or Excel) if you can. ({e})")
        elif isinstance(e, ExtractionRefused):
            message = e.report.reason or "This file is not a valid timetable."
        elif isinstance(e, TimeoutError):
            message = "Reading the timetable took too long. Please try again."
        else:
            message = "The timetable could not be read because of a server problem. Please try again."
        now = _ms(clock.utcnow())
        failed = await col.find_one_and_update(_extracting(upload), {"$set": {
            "status": "failed", "status_updated_at": now, "updated_at": now, "extraction_finished_at": now,
            "extraction_error": message, "failed_stage": "extraction"}})
        return "failed" if failed else None


async def run_by_id(s: Settings, upload_id: str, attempt: int) -> Optional[str]:
    """Worker entry point: loads the upload and runs it if it is still the claimed attempt."""
    doc = await repo().col.find_one({"_id": upload_id, "status": "validating", "validation_attempts": attempt})
    if doc is None:
        return None
    return await run(s, UploadDoc.from_mongo(doc))


ACTIVATABLE_STATUSES = frozenset({"validated", "processing", "extracted"})


def ensure_activatable(upload: UploadDoc) -> None:
    """THE gate before any timetable is created or replaced from an upload (used by the timetable phase).
    Only a confidently valid university timetable passes; uncertain, invalid, failed or unchecked uploads never do."""
    if not is_activatable(upload):
        v = upload.validation or {}
        reason = v.get("reason") if v.get("decision") != "valid" else None
        if upload.status == "extracted" and not (upload.extraction or {}).get("validation_passed", False):
            reason = "The timetable read from this file did not pass its consistency checks."
        raise AppError(reason or "This file has not been confirmed as a university timetable.",
                       code="not_activatable", status_code=409,
                       details=[{"field": "status", "message": upload.status}])


def is_activatable(upload: UploadDoc) -> bool:
    """Validated as a timetable (decision valid) and, once extracted, the extraction passed its checks.
    Extraction never changes the Phase 04 verdict; failed / uncertain / invalid / cancelled never pass."""
    v = upload.validation or {}
    if upload.status not in ACTIVATABLE_STATUSES or v.get("decision") != "valid":
        return False
    return upload.status != "extracted" or bool((upload.extraction or {}).get("validation_passed"))


def outdated_verdict(upload: UploadDoc) -> bool:
    """A refusal by an older version of the document checker. Sharing the file again gets a fresh check."""
    return upload.status in ("needs_review", "invalid") and \
        (upload.validation or {}).get("engine_version") != CLASSIFIER_VERSION


class ValidationDispatcher:
    """Starts validations: on the Celery worker when CELERY_ENABLED, otherwise as background tasks in this
    process (bounded by VALIDATION_CONCURRENCY)."""

    def __init__(self, s: Settings) -> None:
        self.s = s
        self._sem = asyncio.Semaphore(s.validation_concurrency)
        self._tasks: set[asyncio.Task] = set()

    async def submit(self, upload_id: str, *, user_id: Optional[str] = None,
                     only_abandoned: bool = False) -> Optional[UploadDoc]:
        claimed = await claim(upload_id, user_id=user_id, s=self.s, only_abandoned=only_abandoned)
        if claimed is None:
            return None
        if not (self.s.celery_enabled and await self._enqueue(claimed)):
            task = asyncio.create_task(self._run(claimed))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return claimed

    async def _enqueue(self, claimed: UploadDoc) -> bool:
        """Hands the job to the Celery worker. False when Redis cannot be reached: the file is already claimed, so
        it is then processed in this process instead of staying "validating" with nobody working on it."""
        from ...workers.celery_app import sender_for

        def send() -> None:
            sender_for(self.s.redis_url).send_task(
                "uploads.validate", args=[claimed.id, claimed.validation_attempts], ignore_result=True,
                retry=True, retry_policy={"max_retries": 1, "interval_start": 0.2})

        try:
            await asyncio.wait_for(asyncio.to_thread(send), timeout=10)
            return True
        except Exception:
            log.exception("could not queue upload %s; processing it in the API process", claimed.id)
            return False

    async def resume_if_abandoned(self, upload: UploadDoc) -> UploadDoc:
        """Called while the app polls an upload: a job lost in a restart is started again."""
        if upload.status not in ("validating", "processing"):
            return upload
        return await self.submit(upload.id, user_id=upload.user_id, only_abandoned=True) or upload

    async def _run(self, upload: UploadDoc) -> None:
        async with self._sem:
            await run(self.s, upload)

    async def drain(self, timeout: Optional[float] = None) -> None:
        """Waits for in-process validations (shutdown, tests). Finished tasks are dropped here as well, so a
        task whose done-callback has not run yet can never make this loop spin; with `timeout` it raises
        TimeoutError instead of waiting forever."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            self._tasks.difference_update({t for t in self._tasks if t.done()})
            pending = set(self._tasks)
            if not pending:
                return
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                raise TimeoutError(f"{len(pending)} background validation(s) still running")
            await asyncio.wait(pending, timeout=left)
