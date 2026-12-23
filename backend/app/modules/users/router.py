"""Profile endpoints. The account is ALWAYS the one in the verified JWT; no user id is accepted from the client."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ...core.deps import CurrentUser, current_user
from ...schemas.common import ApiResponse, ok
from ..auth import service
from ..auth.models import UserDoc
from ..auth.schemas import ChangePasswordIn, ChangePinIn, DeleteAccountIn, MessageOut, ProfileUpdateIn, TokensOut, UserOut

router = APIRouter(prefix="/users", tags=["profile"])


@router.get("/me", response_model=ApiResponse[UserOut])
async def me(user: CurrentUser = Depends(current_user)):
    return ok(await service.user_view(UserDoc.model_validate(user.doc)))


@router.put("/me", response_model=ApiResponse[UserOut])
async def update_me(body: ProfileUpdateIn, user: CurrentUser = Depends(current_user)):
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    updated = await service.update_profile(user.id, user.role, changes)
    return ok(await service.user_view(updated))


@router.put("/me/password", response_model=ApiResponse[TokensOut])
async def change_password(body: ChangePasswordIn, request: Request, user: CurrentUser = Depends(current_user)):
    tokens = await service.change_password(request.app.state.settings, user.id, body.current_password,
                                           body.new_password, body.remember_me, request.headers.get("user-agent"))
    return ok(tokens)


@router.put("/me/pin", response_model=ApiResponse[TokensOut])
async def change_pin(body: ChangePinIn, request: Request, user: CurrentUser = Depends(current_user)):
    """Quick-start accounts: a new PIN; every other phone is signed out."""
    return ok(await service.change_pin(request.app.state.settings, user.id, body.current_pin, body.new_pin,
                                       request.headers.get("user-agent")))


@router.delete("/me", response_model=ApiResponse[MessageOut])
async def delete_me(body: DeleteAccountIn, user: CurrentUser = Depends(current_user)):
    await service.delete_account(user.id, body.password)
    return ok(MessageOut(message="your account and personal data have been deleted"))
