"""`uploads` collection: one document per file a user shared with the app (master prompt §14)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from database import OwnedModel

FileKind = Literal["pdf", "xls", "xlsx", "csv", "jpeg", "png"]
# received -> validating -> validated | needs_review | invalid      (Phase 04, document validation)
#                         -> failed (the validation itself could not run; retryable)
# validated -> processing -> extracted                               (Phase 05, extraction; same background job)
#                         -> failed (failed_stage "extraction")
# cancelled: set by the owner at any point before extraction.
UploadStatus = Literal["received", "validating", "validated", "needs_review", "invalid", "failed", "processing",
                       "extracted", "cancelled"]
CANCELLABLE: frozenset[str] = frozenset({"received", "validating", "validated", "needs_review", "invalid", "failed",
                                         "processing"})
# Validation may be (re)started from these states; a stale "validating" (crashed worker) is handled separately.
REVALIDATABLE: frozenset[str] = frozenset({"received", "failed", "needs_review", "invalid"})


class UploadDoc(OwnedModel):
    role: Literal["student", "faculty"]  # owner's role when uploading (selects the matching pipeline later)
    original_filename: str  # sanitised display name; never used as a storage path
    file_type: FileKind  # detected from the content, not from the name
    mime_type: str  # canonical MIME of file_type
    declared_mime: Optional[str] = None  # what the sending app said (diagnostics only)
    size_bytes: int
    sha256: str  # computed by the server over the stored bytes
    storage: Literal["gridfs"] = "gridfs"
    gridfs_id: Optional[str] = None  # None once the content has been deleted (cancel / retention)
    status: UploadStatus = "received"
    status_updated_at: datetime
    source: Literal["share", "open_with", "picker"] = "share"
    source_app: Optional[str] = None  # Android package of the sender when known (e.g. com.whatsapp)
    # Present only while the upload is active, so re-sharing a cancelled file creates a new upload.
    # A unique sparse index on it makes per-user duplicate detection race-free.
    dedupe_key: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    # ---- Phase 04: document validation
    validation: Optional[dict] = None  # ai_engine ValidationReport (decision, confidence, reason, steps, metadata)
    validation_progress: Optional[dict] = None  # {"step": 0..10, "total": 10, "key": ..., "name": ...}
    validation_attempts: int = 0
    validation_started_at: Optional[datetime] = None
    validation_finished_at: Optional[datetime] = None
    validation_error: Optional[str] = None  # set when the validation itself failed (status "failed")
    failed_stage: Optional[Literal["validation", "extraction"]] = None  # status "failed": which stage
    # ---- Phase 05: timetable extraction
    extraction_id: Optional[str] = None  # extracted_timetables._id ("<sha256>:<engine version>")
    extraction: Optional[dict] = None  # summary (counts, semester, version, section ids, validation of the result)
    extraction_progress: Optional[dict] = None  # {"step": 0..14, "total": 14, "key": ..., "name": ...}
    extraction_started_at: Optional[datetime] = None
    extraction_finished_at: Optional[datetime] = None
    extraction_error: Optional[str] = None
