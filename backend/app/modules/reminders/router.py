"""Reminder plan and preferences for the phone's local lecture reminders (Phase 09). Owner-scoped."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from ...core import clock
from ...core.deps import CurrentUser, verified_user
from ...core.ratelimit import enforce
from ...schemas.common import ApiResponse, ApiSchema, ok
from . import service

router = APIRouter(prefix="/reminders", tags=["reminders"])


class ReminderPlanItemOut(ApiSchema):
    key: str  # stable: same class + time + text -> same key (the phone keeps its alarm)
    reminder_id: str
    session_id: str
    timetable_id: str
    subject: str
    room: Optional[str] = None
    class_type: str
    class_day: str
    class_start: str
    class_end: str
    remind_day: str
    remind_at: str
    lead_minutes: int
    timezone: str  # the university's time zone: the class times are local to it
    next_fire_at: datetime  # UTC


class ReminderPlanOut(ApiSchema):
    user_id: str
    enabled: bool
    lead_minutes: int
    timetable_id: Optional[str] = None
    version_label: Optional[str] = None
    semester: Optional[str] = None
    revision: int
    generated_at: datetime
    reminders: list[ReminderPlanItemOut]  # empty when reminders are switched off


class PreferencesOut(ApiSchema):
    enabled: bool
    lead_minutes: int
    lead_choices: list[int]
    updated_at: Optional[datetime] = None


class PreferencesIn(ApiSchema):
    enabled: Optional[bool] = None
    lead_minutes: Optional[int] = Field(None, ge=1, le=120)


def _prefs_out(p: dict) -> PreferencesOut:
    return PreferencesOut(enabled=p["enabled"], lead_minutes=p["lead_minutes"], lead_choices=list(service.LEAD_CHOICES),
                          updated_at=p.get("updated_at"))


@router.get("/plan", response_model=ApiResponse[ReminderPlanOut])
async def get_plan(user: CurrentUser = Depends(verified_user)):
    """The reminders your phone should schedule: one per class of your active timetable (a two-slot lab is one
    class), with the next time each one fires."""
    return ok(ReminderPlanOut(**await service.plan(user.id, clock.utcnow())))


@router.get("/preferences", response_model=ApiResponse[PreferencesOut])
async def get_preferences(user: CurrentUser = Depends(verified_user)):
    return ok(_prefs_out(await service.get_preferences(user.id)))


@router.put("/preferences", response_model=ApiResponse[PreferencesOut])
async def put_preferences(body: PreferencesIn, request: Request, user: CurrentUser = Depends(verified_user)):
    """Reminders on/off and how many minutes before a class (default 30). Changes only your reminders."""
    await enforce(request, "reminder_prefs", 60, 3600, identity=user.id)
    p = await service.update_preferences(user.id, enabled=body.enabled, lead_minutes=body.lead_minutes,
                                         tz=request.app.state.settings.default_timezone, now=clock.utcnow())
    return ok(_prefs_out(p))
