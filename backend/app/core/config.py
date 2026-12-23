"""Application settings from environment variables / .env (pydantic-settings).

Profiles (APP_ENV):
  development - readable logs, /docs enabled, permissive CORS for local tools
  production  - JSON logs, /docs disabled unless ENABLE_DOCS=true, strict CORS, debug off
  test        - used by the automated test-suite
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]  # smart_timetable_ai/

GENERATE_HINT = 'generate one with:  python -c "import secrets; print(secrets.token_urlsafe(48))"  (or: python backend/scripts/generate_secret.py)'
_PLACEHOLDER_MARKERS = (
    "change-me", "change_me", "changeme", "change-it", "replace", "placeholder", "example", "yoursecret",
    "secret-key", "secret_key", "insecure", "default", "test-secret", "password", "token_urlsafe",
)
_PROSE_RE = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+){2,}")


def validate_jwt_secret(secret: str | None) -> None:
    """Refuse missing, short, placeholder, phrase-like or low-entropy secrets."""
    s = (secret or "").strip()
    if not s:
        raise ValueError(f"JWT_SECRET is not set; {GENERATE_HINT}")
    if len(s) < 32:
        raise ValueError(f"JWT_SECRET must be at least 32 characters; {GENERATE_HINT}")
    if any(m in s.lower() for m in _PLACEHOLDER_MARKERS) or any(c in s for c in "<> ") or _PROSE_RE.fullmatch(s):
        raise ValueError(f"JWT_SECRET looks like a placeholder or a phrase; {GENERATE_HINT}")
    if len(set(s)) < 10:
        raise ValueError(f"JWT_SECRET is too predictable; {GENERATE_HINT}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), env_file_encoding="utf-8", extra="ignore",
                                      case_sensitive=False)

    app_name: str = "Smart Timetable AI"
    app_version: str = "0.1.0"
    app_env: Literal["development", "production", "test"] = "development"
    api_prefix: str = ""  # master prompt paths are unprefixed (/auth/login, /uploads, ...); set e.g. /api/v1 if needed
    log_level: str = "INFO"
    log_json: bool | None = None  # default: JSON in production, text otherwise
    enable_docs: bool | None = None  # default: on except in production
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)  # comma-separated in .env
    enable_diagnostics: bool = False  # POST /system/db-selftest in production

    # MongoDB (Atlas or self-hosted)
    mongodb_uri: str = ""
    mongodb_db: str = "smart_timetable"
    mongodb_timeout_ms: int = 10000
    mongodb_required: bool = True  # fail fast at startup if MongoDB is unreachable

    # Redis / Celery
    redis_url: str = ""
    celery_enabled: bool = False

    # Authentication (Phase 02)
    jwt_secret: str = ""  # REQUIRED: signs access tokens and peppers one-time codes
    jwt_issuer: str = "smart-timetable-ai"
    jwt_audience: str = "smart-timetable-app"
    access_token_ttl_seconds: int = Field(default=900, ge=5)  # 15 minutes
    refresh_ttl_days_remember: int = Field(default=30, ge=1)  # "Remember me" sessions
    refresh_ttl_hours_session: int = Field(default=24, ge=1)  # sessions without "Remember me"
    verification_code_ttl_minutes: int = 30
    reset_code_ttl_minutes: int = 15
    code_max_attempts: int = 5
    allowed_email_domains: Annotated[list[str], NoDecode] = Field(default_factory=list)  # university domains
    terms_version: str = "2026-12"
    rate_limit_enabled: bool = True

    # Email (verification codes, password reset)
    email_backend: Literal["smtp", "console", "file", "memory"] = "console"
    email_outbox_dir: str = str(ROOT / "storage" / "outbox")  # for EMAIL_BACKEND=file (development)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@smart-timetable.local"
    smtp_starttls: bool = True

    # Uploads
    storage_dir: str = str(ROOT / "storage")
    max_upload_mb: int = Field(default=25, ge=1, le=100)  # per shared file (Android client uses the same 25)
    # ---- Phase 04: document validation (runs on the Celery worker when CELERY_ENABLED, else in the API process)
    ocr_enabled: bool = True  # needs the tesseract binary; without it images end as "needs_review", never accepted
    validation_concurrency: int = Field(default=2, ge=1, le=16)  # in-process validations at the same time
    validation_timeout_seconds: int = Field(default=180, ge=10, le=1800)
    # ---- Phase 05: timetable extraction (chained after a valid validation, in the same background job)
    extraction_enabled: bool = True
    extraction_timeout_seconds: int = Field(default=1500, ge=10, le=3600)  # an 80-page scan needs ~8 min of OCR
    default_timezone: str = "Asia/Karachi"

    @field_validator("log_json", "enable_docs", mode="before")
    @classmethod
    def _empty_is_auto(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("cors_origins", "allowed_email_domains", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v

    @field_validator("allowed_email_domains")
    @classmethod
    def _lower(cls, v: list[str]) -> list[str]:
        return [d.lower().lstrip("@") for d in v]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def json_logs(self) -> bool:
        return self.is_production if self.log_json is None else self.log_json

    @property
    def docs_enabled(self) -> bool:
        return (not self.is_production) if self.enable_docs is None else self.enable_docs

    def check(self) -> None:
        """Startup validation. Raises ValueError with an actionable message."""
        problems = []
        if not self.mongodb_uri and self.mongodb_required:
            problems.append("MONGODB_URI is not set (MongoDB Atlas: mongodb+srv://USER:PASSWORD@CLUSTER/...)")
        try:  # always required: every profile issues signed tokens
            validate_jwt_secret(self.jwt_secret)
        except ValueError as e:
            problems.append(str(e))
        if self.is_production and self.email_backend != "smtp":
            problems.append("EMAIL_BACKEND must be smtp in production (verification and reset codes must reach users)")
        if self.email_backend == "smtp" and not self.smtp_host:
            problems.append("EMAIL_BACKEND=smtp requires SMTP_HOST")
        if self.celery_enabled and not self.redis_url:
            problems.append("CELERY_ENABLED=true requires REDIS_URL")
        if self.is_production and "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must not contain '*' in production")
        if problems:
            raise ValueError("invalid configuration:\n  - " + "\n  - ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
