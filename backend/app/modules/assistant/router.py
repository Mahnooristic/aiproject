"""POST /assistant/ask: questions about YOUR active timetable (Phase 08). Read-only, owner-scoped."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from database import C, get_db

from ...core import clock
from ...core.deps import CurrentUser, verified_user
from ...core.ratelimit import enforce
from ...schemas.common import ApiResponse, ApiSchema, ok
from ..timetables.schedule import local_now, next_class
from .engine import answer

router = APIRouter(prefix="/assistant", tags=["assistant"])


class AskIn(ApiSchema):
    question: str = Field(min_length=1, max_length=300)


class AnswerOut(ApiSchema):
    question: str
    intent: str
    answer: str
    session_ids: list[str] = []  # the classes the answer is based on
    suggestions: list[str] = []
    grounded: bool  # the answer comes from your timetable records


@router.post("/ask", response_model=ApiResponse[AnswerOut])
async def ask(body: AskIn, request: Request, user: CurrentUser = Depends(verified_user)):
    """Answers from your own lecture records only; never another user's, never invented."""
    await enforce(request, "assistant", 120, 3600, identity=user.id)
    tz = request.app.state.settings.default_timezone
    lectures = [d async for d in get_db()[C.LECTURES].find({"user_id": user.id})]
    now = clock.utcnow()
    a = answer(body.question, lectures, local_now(now, tz), next_class(lectures, now, tz))
    return ok(AnswerOut(question=body.question, intent=a.intent, answer=a.text,
                        session_ids=[s["session_id"] for s in a.sessions if "session_id" in s],
                        suggestions=a.suggestions, grounded=a.intent not in ("unknown", "help", "no_timetable")))
