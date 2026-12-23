"""POST /auth/* - paths exactly as in the master prompt."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request

from ...core.ratelimit import enforce, limit
from ...schemas.common import ApiResponse, ok
from . import service
from .schemas import (
    EmailIn, FacultyRegisterIn, LoginIn, LogoutIn, MessageOut, RefreshIn, RegisteredOut, ResetPasswordIn,
    QuickStartIn, StudentRegisterIn, TokensOut, VerifyEmailIn,
)

router = APIRouter(prefix="/auth", tags=["auth"])

SAME_ANSWER_RESET = "if an account exists for this email, a reset code has been sent"
SAME_ANSWER_RESEND = "if this email belongs to an unverified account, a new code has been sent"


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/register/student", status_code=201, response_model=ApiResponse[RegisteredOut],
             dependencies=[Depends(limit("register", 10, 3600))])
async def register_student(body: StudentRegisterIn, request: Request, tasks: BackgroundTasks):
    user = await service.register(request.app.state.settings, body, tasks)
    return ok(RegisteredOut(user=await service.user_view(user),
                            message="account created; enter the 6-digit code sent to your email"))


@router.post("/register/faculty", status_code=201, response_model=ApiResponse[RegisteredOut],
             dependencies=[Depends(limit("register", 10, 3600))])
async def register_faculty(body: FacultyRegisterIn, request: Request, tasks: BackgroundTasks):
    user = await service.register(request.app.state.settings, body, tasks)
    return ok(RegisteredOut(user=await service.user_view(user),
                            message="account created; enter the 6-digit code sent to your email"))


@router.post("/quick-start", response_model=ApiResponse[TokensOut])
async def quick_start(body: QuickStartIn, request: Request):
    # per roll number; a class signing up on the campus Wi-Fi shares one address
    await enforce(request, "quick_start", 10, 3600, identity=body.registration_number, per_ip=300)
    return ok(await service.quick_start(request.app.state.settings, body, _ua(request)))


@router.post("/login", response_model=ApiResponse[TokensOut])
async def login(body: LoginIn, request: Request):
    await enforce(request, "login", 10, 300, identity=body.login)
    return ok(await service.login(request.app.state.settings, body.login, body.password, body.remember_me, _ua(request)))


@router.post("/refresh", response_model=ApiResponse[TokensOut], dependencies=[Depends(limit("refresh", 60, 300))])
async def refresh(body: RefreshIn, request: Request):
    return ok(await service.refresh(request.app.state.settings, body.refresh_token, _ua(request)))


@router.post("/logout", response_model=ApiResponse[MessageOut])
async def logout(body: LogoutIn):
    await service.logout(body.refresh_token, body.all_devices)
    return ok(MessageOut(message="logged out" + (" on all devices" if body.all_devices else "")))


@router.post("/verify-email", response_model=ApiResponse[MessageOut])
async def verify_email(body: VerifyEmailIn, request: Request):
    # Unauthenticated: returns no account data (the app reloads its profile via GET /users/me).
    await enforce(request, "verify", 10, 900, identity=body.email)
    await service.verify_email(request.app.state.settings, body.email, body.code)
    return ok(MessageOut(message="email verified"))


@router.post("/resend-verification", response_model=ApiResponse[MessageOut])
async def resend_verification(body: EmailIn, request: Request, tasks: BackgroundTasks):
    await enforce(request, "resend", 5, 3600, identity=body.email)
    await service.resend_verification(request.app.state.settings, body.email, tasks)
    return ok(MessageOut(message=SAME_ANSWER_RESEND))


@router.post("/forgot-password", response_model=ApiResponse[MessageOut])
async def forgot_password(body: EmailIn, request: Request, tasks: BackgroundTasks):
    await enforce(request, "forgot", 5, 3600, identity=body.email)
    await service.forgot_password(request.app.state.settings, body.email, tasks)
    return ok(MessageOut(message=SAME_ANSWER_RESET))


@router.post("/reset-password", response_model=ApiResponse[MessageOut])
async def reset_password(body: ResetPasswordIn, request: Request):
    await enforce(request, "reset", 10, 900, identity=body.email)
    await service.reset_password(request.app.state.settings, body.email, body.code, body.new_password)
    return ok(MessageOut(message="password updated; please log in with your new password"))
