"""Password hashing (Argon2id), JWT access tokens, opaque refresh tokens and one-time codes."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from . import clock
from .config import Settings

# Argon2id explicitly (RFC 9106 second recommended option: m=64 MiB, t=3, p=4).
_ph = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4, hash_len=32, salt_len=16, type=Type.ID)
# Constant-time-ish dummy verification for unknown users (prevents user enumeration by timing).
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _ph.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _ph.check_needs_rehash(password_hash)


# ------------------------------------------------------------------ JWT access tokens

class TokenError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    role: str
    token_version: int
    jti: str


def create_access_token(s: Settings, user_id: str, role: str, token_version: int) -> tuple[str, int]:
    now = int(clock.utcnow().timestamp())
    payload = {
        "sub": user_id, "role": role, "tv": token_version, "type": "access",
        "iss": s.jwt_issuer, "aud": s.jwt_audience, "iat": now, "nbf": now,
        "exp": now + s.access_token_ttl_seconds, "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256"), s.access_token_ttl_seconds


def decode_access_token(s: Settings, token: str) -> AccessClaims:
    try:
        data = jwt.decode(
            token, s.jwt_secret, algorithms=["HS256"], issuer=s.jwt_issuer, audience=s.jwt_audience,
            # All time claims are checked below against the single application clock.
            options={"require": ["exp", "iat", "sub", "iss", "aud", "type", "jti"],
                     "verify_exp": False, "verify_nbf": False, "verify_iat": False},
        )
    except jwt.PyJWTError:
        raise TokenError("invalid_token", "invalid access token")
    now = int(clock.utcnow().timestamp())
    leeway = 30  # small tolerance for clock skew between API instances
    if now >= int(data["exp"]):
        raise TokenError("token_expired", "access token expired")
    if int(data.get("nbf", data["iat"])) > now + leeway or int(data["iat"]) > now + leeway:
        raise TokenError("invalid_token", "access token is not valid yet")
    if data.get("type") != "access" or data.get("role") not in ("student", "faculty"):
        raise TokenError("invalid_token", "invalid access token")
    return AccessClaims(user_id=str(data["sub"]), role=data["role"], token_version=int(data.get("tv", -1)), jti=data["jti"])


# ------------------------------------------------------------------ opaque tokens and one-time codes

def new_refresh_token() -> tuple[str, str]:
    """(token for the client, sha256 stored server-side). 384 bits of entropy."""
    t = secrets.token_urlsafe(48)
    return t, sha256(t)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_code() -> str:
    """6-digit one-time code (verification / password reset)."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(s: Settings, purpose: str, user_id: str, code: str) -> str:
    """HMAC with the server secret as pepper: a leaked database alone does not reveal valid codes."""
    msg = f"{purpose}:{user_id}:{code.strip()}".encode()
    return hmac.new(s.jwt_secret.encode(), msg, hashlib.sha256).hexdigest()


def codes_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)
