"""Upload endpoints (master prompt §15). Every route resolves the owner from the JWT.

`POST /uploads` checks the token, email verification and the rate limit **before** reading the body,
so unauthenticated clients cannot make the server buffer large files.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException

from ...core.bodylimit import PayloadTooLarge
from ...core.deps import CurrentUser, verified_user
from ...core.errors import AppError
from ...core.ratelimit import enforce
from ...schemas.common import ApiResponse, ok
from . import service
from .processing import outdated_verdict
from .schemas import PreviewOut, UploadLimitsOut, UploadListOut, UploadOut
from .validation import SUPPORTED_EXTENSIONS

router = APIRouter(tags=["uploads"])

_FORM_DOC = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["file"],
    "properties": {
        "file": {"type": "string", "format": "binary",
                 "description": "Exactly one PDF, XLS, XLSX, CSV, JPG/JPEG or PNG file (MAX_UPLOAD_MB, default 25)"},
        "source": {"type": "string", "enum": ["share", "open_with", "picker"], "default": "share"},
        "source_app": {"type": "string", "description": "Android package of the sending app, e.g. com.whatsapp"},
        "client_sha256": {"type": "string", "description": "SHA-256 computed on the phone; must match"},
    }}}}}}


def _text(form, key: str) -> Optional[str]:
    v = form.get(key)
    return v if isinstance(v, str) else None


@router.post("/uploads", status_code=201, response_model=ApiResponse[UploadOut], openapi_extra=_FORM_DOC,
             responses={200: {"description": "Duplicate: this user already uploaded the same file (same SHA-256)"}})
async def create_upload(request: Request, response: Response, user: CurrentUser = Depends(verified_user)):
    s = request.app.state.settings
    await enforce(request, "upload", 30, 3600, identity=user.id, per_ip=3000)
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise AppError("Send the file as multipart/form-data in a field named 'file'.", code="unsupported_media_type",
                       status_code=415)
    try:
        form = await request.form(max_files=1, max_fields=5, max_part_size=4096)
    except PayloadTooLarge:
        raise
    except (MultiPartException, StarletteHTTPException) as e:  # Starlette wraps parser errors in HTTPException
        if "Too many files" in str(getattr(e, "detail", e)):
            raise AppError("Share one timetable file at a time.", code="too_many_files", status_code=400) from None
        raise AppError("The upload could not be read. Please try again.", code="invalid_upload",
                       status_code=400) from None
    try:  # temp files of the multipart parser are removed in every case
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise AppError("No file was received (field 'file').", code="validation_error", status_code=422,
                           details=[{"field": "file", "message": "required"}])
        source = _text(form, "source") or "share"
        if source not in ("share", "open_with", "picker"):
            raise AppError("source must be share, open_with or picker", code="validation_error", status_code=422,
                           details=[{"field": "source", "message": "share | open_with | picker"}])
        upload, duplicate = await service.create_upload(
            s, user_id=user.id, role=user.role, f=file.file, filename=file.filename,
            declared_mime=file.content_type, source=source, source_app=_text(form, "source_app"),
            client_sha256=_text(form, "client_sha256"))
    finally:
        await form.close()
    dispatcher = request.app.state.validation
    if duplicate:
        response.status_code = 200
        if upload.status in ("received", "failed") or outdated_verdict(upload):  # never finished / old checker
            upload = await dispatcher.submit(upload.id, user_id=user.id) or upload
        else:
            upload = await dispatcher.resume_if_abandoned(upload)
    else:
        # Validation starts right away (background); the app follows it with GET /uploads/{id}.
        upload = await dispatcher.submit(upload.id, user_id=user.id) or upload
    return ok(UploadOut.of(upload, duplicate=duplicate))


@router.get("/uploads", response_model=ApiResponse[UploadListOut])
async def list_uploads(request: Request, limit: int = Query(20, ge=1, le=100),
                       user: CurrentUser = Depends(verified_user)):
    s = request.app.state.settings
    items = await service.list_uploads(user.id, limit)
    return ok(UploadListOut(items=[UploadOut.of(u) for u in items],
                            limits=UploadLimitsOut(max_bytes=service.max_bytes(s),
                                                   extensions=sorted(SUPPORTED_EXTENSIONS))))


@router.get("/uploads/{upload_id}", response_model=ApiResponse[UploadOut])
async def get_upload(upload_id: str, request: Request, user: CurrentUser = Depends(verified_user)):
    upload = await service.get_upload(user.id, upload_id)
    return ok(UploadOut.of(await request.app.state.validation.resume_if_abandoned(upload)))


@router.post("/uploads/{upload_id}/validate", response_model=ApiResponse[UploadOut])
async def revalidate_upload(upload_id: str, request: Request, user: CurrentUser = Depends(verified_user)):
    """Retry: checks the stored file again (after a failed check, or for an uncertain / invalid result)."""
    await enforce(request, "revalidate", 20, 3600, identity=user.id, per_ip=2000)
    current = await service.get_upload(user.id, upload_id)  # 404 for someone else's upload
    started = await request.app.state.validation.submit(current.id, user_id=user.id)
    if started is None:
        raise AppError(f"This upload cannot be checked again now (status: {current.status}).",
                       code="not_revalidatable", status_code=409,
                       details=[{"field": "status", "message": current.status}])
    return ok(UploadOut.of(started))


@router.get("/uploads/{upload_id}/preview", response_model=ApiResponse[PreviewOut])
async def preview_upload(upload_id: str, section: Optional[str] = Query(None, max_length=80),
                         user: CurrentUser = Depends(verified_user)):
    """The timetable read from the file (Phase 05): all sections, and the lectures of `?section=` (or of the
    only section). Available once the upload is `extracted`; only the owner can read it."""
    return ok(await service.preview(user.id, upload_id, section))


@router.post("/uploads/{upload_id}/cancel", response_model=ApiResponse[UploadOut])
async def cancel_upload(upload_id: str, user: CurrentUser = Depends(verified_user)):
    return ok(UploadOut.of(await service.cancel_upload(user.id, upload_id)))
