"""Personal timetable endpoints (Phase 06). The owner is always the authenticated user (JWT)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request

from ...core.deps import CurrentUser, verified_user
from ...core.ratelimit import enforce
from ...schemas.common import ApiResponse, ok
from ..auth.schemas import MessageOut
from . import service
from .schemas import (AliasOut, CandidateOut, ConfirmIn, DashboardOut, DraftIn, HistoryItemOut, LectureRecordOut,
                      MatchOut, NextClassOut, NotificationOut, ReminderOut, SessionEditIn, TimetableBriefOut,
                      TimetableListOut, TimetableOut, VersionCheckOut, VersionRecordOut)
from . import versions

router = APIRouter(prefix="/timetables", tags=["timetables"])
_DAY = Query(None, pattern="^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)$",
             description="Only this day (daily schedule)")


@router.get("/match", response_model=ApiResponse[MatchOut])
async def match(upload_id: str = Query(min_length=32, max_length=32), user: CurrentUser = Depends(verified_user)):
    """Which section (student) or printed name (faculty) of this timetable is yours. Read-only."""
    m, _, _ = await service.match(user.id, upload_id)
    return ok(MatchOut(upload_id=upload_id, kind=m.kind, status=m.status, message=m.message, query=m.query,
                       selected=m.selected, method=m.method, multiple=m.kind == "faculty",
                       candidates=[CandidateOut(**c.model_dump()) for c in m.candidates], evidence=m.evidence,
                       warnings=m.warnings))


@router.post("/drafts", status_code=201, response_model=ApiResponse[TimetableOut])
async def create_draft(body: DraftIn, request: Request, user: CurrentUser = Depends(verified_user)):
    """Generates your personal timetable for review. Nothing is activated until you confirm it."""
    await enforce(request, "timetable_draft", 60, 3600, identity=user.id)
    t = await service.create_draft(user.id, body.upload_id, body.keys)
    out = TimetableOut.of(t)
    out.version_check = VersionCheckOut(**await service.comparison(user.id, t.id))
    return ok(out)


@router.get("/version-check", response_model=ApiResponse[VersionCheckOut])
async def version_check(upload_id: str = Query(min_length=32, max_length=32), user: CurrentUser = Depends(verified_user)):
    """How a shared file relates to YOUR active timetable (before any timetable is generated from it)."""
    return ok(VersionCheckOut(**await versions.check_upload(user.id, upload_id)))


@router.get("/history", response_model=ApiResponse[list[HistoryItemOut]])
async def history(limit: int = Query(30, ge=1, le=100), user: CurrentUser = Depends(verified_user)):
    """Your version history: the active timetable, archived ones and versions you chose not to use."""
    return ok([HistoryItemOut(id=t.id, status="archived" if t.status == "superseded" else t.status,
                              upload_id=t.upload_id, semester=t.semester, version_label=t.version_label,
                              labels=t.match.labels, session_count=len(t.sessions), created_at=t.created_at,
                              confirmed_at=t.confirmed_at, filename=t.filename, archived_at=t.archived_at or
                              t.superseded_at, archived_reason=t.archived_reason, replaced_by=t.replaced_by,
                              declined_at=t.declined_at) for t in await service.history(user.id, limit)])


@router.get("/versions", response_model=ApiResponse[list[VersionRecordOut]])
async def version_registry(limit: int = Query(50, ge=1, le=200), user: CurrentUser = Depends(verified_user)):
    """Version metadata of every timetable file you shared (newest first)."""
    return ok([VersionRecordOut(id=d["_id"], **{k: d.get(k) for k in VersionRecordOut.model_fields if k != "id"})
               for d in await versions.list_versions(user.id, limit)])


@router.get("", response_model=ApiResponse[TimetableListOut])
async def list_timetables(limit: int = Query(20, ge=1, le=50), user: CurrentUser = Depends(verified_user)):
    items = await service.list_timetables(user.id, limit)
    return ok(TimetableListOut(
        items=[TimetableBriefOut(id=t.id, status=t.status, upload_id=t.upload_id, semester=t.semester,
                                 version_label=t.version_label, labels=t.match.labels, session_count=len(t.sessions),
                                 created_at=t.created_at, confirmed_at=t.confirmed_at) for t in items],
        active_id=next((t.id for t in items if t.status == "active"), None)))


@router.get("/active", response_model=ApiResponse[TimetableOut])
async def active(day: Optional[str] = _DAY, user: CurrentUser = Depends(verified_user)):
    return ok(TimetableOut.of(await service.active(user.id), day))


@router.get("/aliases", response_model=ApiResponse[list[AliasOut]])
async def aliases(user: CurrentUser = Depends(verified_user)):
    return ok([AliasOut(id=a.id, alias_key=a.alias_key, label=a.label, created_at=a.created_at)
               for a in await service.list_aliases(user.id)])


@router.delete("/aliases/{alias_id}", response_model=ApiResponse[MessageOut])
async def delete_alias(alias_id: str, user: CurrentUser = Depends(verified_user)):
    await service.delete_alias(user.id, alias_id)
    return ok(MessageOut(message="alias removed"))


@router.get("/{timetable_id}", response_model=ApiResponse[TimetableOut])
async def get_timetable(timetable_id: str, day: Optional[str] = _DAY, user: CurrentUser = Depends(verified_user)):
    return ok(TimetableOut.of(await service.get(user.id, timetable_id), day))


@router.patch("/{timetable_id}/sessions/{session_id}", response_model=ApiResponse[TimetableOut])
async def edit_session(timetable_id: str, session_id: str, body: SessionEditIn,
                       user: CurrentUser = Depends(verified_user)):
    """Correct the subject, room or teacher of one class before confirming (times come from the timetable)."""
    changes = body.model_dump(exclude_unset=True)
    return ok(TimetableOut.of(await service.edit_session(user.id, timetable_id, session_id, changes)))


@router.get("/{timetable_id}/comparison", response_model=ApiResponse[VersionCheckOut])
async def comparison(timetable_id: str, user: CurrentUser = Depends(verified_user)):
    """Old and new version and the differences in your classes (fresh against your current active timetable)."""
    return ok(VersionCheckOut(**await service.comparison(user.id, timetable_id)))


@router.post("/{timetable_id}/confirm", response_model=ApiResponse[TimetableOut])
async def confirm(timetable_id: str, request: Request, body: Optional[ConfirmIn] = None,
                  user: CurrentUser = Depends(verified_user)):
    """Replace Timetable: activates this draft for you only, atomically (archive old, activate new, lecture
    records, dashboard, cancel old reminders, schedule new ones, history)."""
    b = body or ConfirmIn()
    tz = request.app.state.settings.default_timezone
    return ok(TimetableOut.of(await service.confirm(user.id, timetable_id, switch_semester=b.switch_semester,
                                                    accept_older=b.accept_older, accept_unknown=b.accept_unknown,
                                                    tz=tz)))


@router.post("/{timetable_id}/keep", response_model=ApiResponse[TimetableOut])
async def keep_current(timetable_id: str, user: CurrentUser = Depends(verified_user)):
    """Keep Current: your active timetable stays; this version is recorded as declined."""
    return ok(TimetableOut.of(await service.keep_current(user.id, timetable_id)))


@router.post("/{timetable_id}/cancel", response_model=ApiResponse[TimetableOut])
async def cancel(timetable_id: str, user: CurrentUser = Depends(verified_user)):
    return ok(TimetableOut.of(await service.cancel(user.id, timetable_id)))


# ---------------------------------------------------------------- Phase 07: dashboard and reminders (per user)
me_router = APIRouter(tags=["dashboard"])


def _reminder(d: dict) -> ReminderOut:
    return ReminderOut(id=d["_id"], **{k: d.get(k) for k in ReminderOut.model_fields if k != "id"})


def _today(request: Request) -> str:
    from zoneinfo import ZoneInfo

    from ...core import clock

    tz = ZoneInfo(request.app.state.settings.default_timezone)
    return clock.utcnow().replace(tzinfo=ZoneInfo("UTC")).astimezone(tz).strftime("%A")


@me_router.get("/dashboard", response_model=ApiResponse[DashboardOut])
async def dashboard(request: Request, day: Optional[str] = _DAY, user: CurrentUser = Depends(verified_user)):
    """Your active timetable at a glance: version, today's classes, next reminder, a version waiting for you."""
    from ...core import clock

    today = day or _today(request)
    tz = request.app.state.settings.default_timezone
    d = await service.dashboard(user.id, today, tz)
    st = d["state"] or {}
    nc = d["next_class"]
    return ok(DashboardOut(
        has_timetable=bool(st), active_timetable_id=st.get("active_timetable_id"), semester=st.get("semester"),
        version_label=st.get("version_label"), university=st.get("university"), labels=st.get("labels", []),
        session_count=st.get("session_count", 0), lab_count=st.get("lab_count", 0),
        reminders_scheduled=st.get("reminders_scheduled", 0), revision=st.get("revision", 0),
        activated_at=st.get("activated_at"), today=today,
        today_classes=[LectureRecordOut(**{k: x.get(k) for k in LectureRecordOut.model_fields}) for x in d["lectures"]],
        next_reminder=_reminder(d["next_reminder"]) if d["next_reminder"] else None,
        next_class=NextClassOut(**{k: nc.get(k) for k in NextClassOut.model_fields}) if nc else None,
        server_time=clock.utcnow(), timezone=tz,
        pending_review_id=d["pending_draft"].id if d["pending_draft"] else None))


@me_router.get("/notifications", response_model=ApiResponse[list[NotificationOut]])
async def notifications(limit: int = Query(50, ge=1, le=200), user: CurrentUser = Depends(verified_user)):
    """Your notifications: upcoming class reminders first, then timetable events (newest first)."""
    return ok([NotificationOut(**n) for n in await service.notifications(user.id, limit)])


@me_router.get("/reminders", response_model=ApiResponse[list[ReminderOut]])
async def reminders(status: str = Query("scheduled", pattern="^(scheduled|cancelled|all)$"),
                    user: CurrentUser = Depends(verified_user)):
    """Your class reminder records (one per class, 30 minutes before it starts), soonest first; `next_fire_at` is
    computed now. The phone schedules them as local alarms from `GET /reminders/plan` (Phase 09)."""
    from database import C, get_db

    from ...core import clock
    from ..reminders.service import with_next_fire

    flt = {"user_id": user.id} | ({} if status == "all" else {"status": status})
    docs = [d async for d in get_db()[C.REMINDERS].find(flt).limit(500)]
    return ok([_reminder(d) for d in with_next_fire(docs, clock.utcnow())])
