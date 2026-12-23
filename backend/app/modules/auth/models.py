"""MongoDB documents for authentication and profiles (collections registered in database/indexes.py)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import Field

from database import MongoModel, OwnedModel

Role = Literal["student", "faculty"]


class UserDoc(MongoModel):
    role: Role
    full_name: str
    email: str  # lower-case
    username: str  # lower-case
    department: str
    password_hash: str
    email_verified: bool = False
    email_verified_at: Optional[datetime] = None
    token_version: int = 0
    status: Literal["active", "disabled"] = "active"
    last_login_at: Optional[datetime] = None
    password_changed_at: Optional[datetime] = None
    # Quick-start accounts: password_hash holds the PIN once `pin_set`. Wrong PINs are counted on the account
    # itself, so guessing from many addresses does not help.
    pin_set: bool = False
    pin_failures: int = 0
    pin_locked_until: Optional[datetime] = None
    pin_reset_until: Optional[datetime] = None  # an administrator allowed the next sign-in to choose a PIN


class StudentProfileDoc(OwnedModel):
    registration_number: str  # upper-case
    program: str
    batch: str
    section: Optional[str] = None
    terms_version: str
    terms_accepted_at: datetime


class FacultyProfileDoc(OwnedModel):
    employee_id: str  # upper-case; account identification only (not printed in timetables)


class RefreshTokenDoc(OwnedModel):
    token_hash: str
    family_id: str
    remember: bool
    expires_at: datetime
    used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    revoked_reason: Optional[str] = None
    replaced_by: Optional[str] = None
    user_agent: Optional[str] = Field(default=None, max_length=300)


class OneTimeCodeDoc(OwnedModel):
    code_hash: str
    expires_at: datetime
    attempts: int = 0
