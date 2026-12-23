"""Authentication dependencies. Ownership ALWAYS comes from the verified JWT, never from the request body."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .errors import ForbiddenError, UnauthorizedError
from .security import TokenError, decode_access_token

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: str
    role: str
    email_verified: bool
    doc: dict


class AuthError(UnauthorizedError):
    pass


async def current_user(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> CurrentUser:
    from ..modules.auth.service import users_repo

    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise AuthError("authentication required", code="not_authenticated")
    try:
        claims = decode_access_token(request.app.state.settings, creds.credentials)
    except TokenError as e:
        raise AuthError(e.message, code=e.code)
    user = await users_repo().get(claims.user_id)
    if user is None or user.status != "active":
        raise AuthError("account not found or disabled", code="invalid_token")
    # token_version changes on password change/reset and invalidates every outstanding access token.
    if user.token_version != claims.token_version or user.role != claims.role:
        raise AuthError("session is no longer valid; please log in again", code="session_revoked")
    return CurrentUser(id=user.id, role=user.role, email_verified=user.email_verified, doc=user.model_dump())


async def verified_user(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    if not user.email_verified:
        raise ForbiddenError("please verify your email address first", code="email_not_verified")
    return user


def require_role(*roles: str):
    async def dep(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise ForbiddenError("this action is not available for your role", code="wrong_role")
        return user
    return dep
