"""Request / response schemas for authentication and profiles."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal, Optional

from pydantic import EmailStr, Field, field_validator, model_validator

from ...schemas.common import ApiSchema

USERNAME_RE = re.compile(r"^[a-z0-9_.]{3,32}$")
BATCH_RE = re.compile(r"^(FA|SP)\d{2}$")
PROGRAM_RE = re.compile(r"^[A-Z]{2,6}$")
SECTION_RE = re.compile(r"^[A-Z][A-Z ]{0,19}$")
REG_NO_RE = re.compile(r"^[A-Z0-9][A-Z0-9/-]{3,29}$")
CUI_REG_NO_RE = re.compile(r"^((?:FA|SP)\d{2})-([A-Z]{2,6})-(\d{3})$")  # e.g. SP25-BCS-001
EMPLOYEE_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9/-]{1,29}$")
COMMON_PASSWORDS = {"password1", "password123", "12345678a", "qwerty123", "abc12345", "comsats123", "pakistan123",
                    "iloveyou1", "letmein123", "welcome123", "admin1234"}


def _clean(v: str) -> str:
    return " ".join(v.split())


def check_password(pw: str, *, username: str = "", email: str = "") -> str:
    if len(pw) < 8 or len(pw) > 128:
        raise ValueError("password must be 8-128 characters")
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        raise ValueError("password must contain letters and digits")
    low = pw.lower()
    if low in COMMON_PASSWORDS:
        raise ValueError("this password is too common")
    if username and username.lower() in low or email and email.split("@")[0].lower() in low and len(email.split("@")[0]) >= 4:
        raise ValueError("password must not contain your username or email name")
    return pw


class _PasswordPair(ApiSchema):
    password: str = Field(min_length=1, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _pair(self):
        if self.password != self.confirm_password:
            raise ValueError("passwords do not match")
        check_password(self.password, username=getattr(self, "username", ""), email=str(getattr(self, "email", "")))
        return self


class _RegisterBase(_PasswordPair):
    full_name: str = Field(min_length=3, max_length=100)
    email: EmailStr
    username: str
    department: str = Field(min_length=2, max_length=100)

    @field_validator("full_name", "department")
    @classmethod
    def _c(cls, v: str) -> str:
        v = _clean(v)
        if not re.match(r"^[^\W\d_]", v):
            raise ValueError("must start with a letter")
        return v

    @field_validator("username")
    @classmethod
    def _u(cls, v: str) -> str:
        v = v.strip().lower()
        if not USERNAME_RE.match(v) or v.startswith(".") or v.endswith("."):
            raise ValueError("3-32 characters: letters, digits, '_' or '.'")
        return v

    @field_validator("email")
    @classmethod
    def _e(cls, v: str) -> str:
        return str(v).strip().lower()


class StudentRegisterIn(_RegisterBase):
    registration_number: str
    program: str
    batch: str
    section: Optional[str] = Field(default=None, max_length=20, description="A, B, ... ; empty for single-section batches")
    accept_terms: bool

    @field_validator("registration_number")
    @classmethod
    def _r(cls, v: str) -> str:
        v = v.strip().upper()
        if not REG_NO_RE.match(v):
            raise ValueError("invalid registration number (e.g. SP25-BCS-001)")
        return v

    @field_validator("program")
    @classmethod
    def _p(cls, v: str) -> str:
        v = v.strip().upper()
        if not PROGRAM_RE.match(v):
            raise ValueError("program code of 2-6 letters, e.g. BCS")
        return v

    @field_validator("batch")
    @classmethod
    def _b(cls, v: str) -> str:
        v = v.strip().upper().replace("-", "").replace(" ", "")
        if not BATCH_RE.match(v):
            raise ValueError("batch like SP25 or FA26")
        return v

    @field_validator("section")
    @classmethod
    def _s(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        v = _clean(v).upper()
        if not SECTION_RE.match(v):
            raise ValueError("section like A or B (leave empty if your batch has one section)")
        return v

    @field_validator("accept_terms")
    @classmethod
    def _t(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("you must accept the terms to register")
        return v

    @model_validator(mode="after")
    def _consistent(self):
        m = CUI_REG_NO_RE.match(self.registration_number)
        if m and (m.group(1) != self.batch or m.group(2) != self.program):
            raise ValueError(f"registration number {self.registration_number} does not match batch {self.batch} "
                             f"and program {self.program}")
        return self


def check_pin(pin: str) -> str:
    """Six digits, not one of the few that everybody tries first."""
    pin = pin.strip()
    if not re.fullmatch(r"[0-9]{6}", pin):
        raise ValueError("the PIN has 6 digits")
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:])}
    if len(set(pin)) < 3 or steps in ({1}, {9}) or pin[:3] == pin[3:]:
        raise ValueError("this PIN is too easy to guess; choose another one")
    return pin


class QuickStartIn(ApiSchema):
    """Student sign-in without email or password: name, batch, program, roll number, section and a PIN. The PIN is
    chosen at the first sign-in and required at every later one."""

    full_name: str = Field(min_length=3, max_length=100)
    program: str
    batch: str
    roll_number: str = Field(pattern=r"^\s*\d{1,3}\s*$")
    section: Optional[str] = Field(default=None, max_length=20)
    pin: str = Field(max_length=20)

    @field_validator("pin")
    @classmethod
    def _pin(cls, v: str) -> str:
        return check_pin(v)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _RegisterBase._c(v)

    @field_validator("program")
    @classmethod
    def _p(cls, v: str) -> str:
        return StudentRegisterIn._p(v)

    @field_validator("batch")
    @classmethod
    def _b(cls, v: str) -> str:
        return StudentRegisterIn._b(v)

    @field_validator("section")
    @classmethod
    def _s(cls, v: Optional[str]) -> Optional[str]:
        return StudentRegisterIn._s(v)

    @property
    def registration_number(self) -> str:
        return f"{self.batch}-{self.program}-{self.roll_number.strip().zfill(3)}"


class FacultyRegisterIn(_RegisterBase):
    employee_id: str

    @field_validator("employee_id")
    @classmethod
    def _id(cls, v: str) -> str:
        v = v.strip().upper()
        if not EMPLOYEE_ID_RE.match(v):
            raise ValueError("invalid employee ID")
        return v


class LoginIn(ApiSchema):
    login: str = Field(min_length=3, max_length=254, description="username or email")
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = False


class RefreshIn(ApiSchema):
    refresh_token: str = Field(min_length=20, max_length=200)


class LogoutIn(RefreshIn):
    all_devices: bool = False


class EmailIn(ApiSchema):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def _e(cls, v: str) -> str:
        return str(v).strip().lower()


class VerifyEmailIn(EmailIn):
    code: str = Field(pattern=r"^\s*\d{6}\s*$")


class ResetPasswordIn(EmailIn):
    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    new_password: str = Field(min_length=1, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _pair(self):
        if self.new_password != self.confirm_password:
            raise ValueError("passwords do not match")
        check_password(self.new_password, email=self.email)
        return self


class ChangePasswordIn(ApiSchema):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)
    confirm_password: str = Field(min_length=1, max_length=128)
    remember_me: bool = True

    @model_validator(mode="after")
    def _pair(self):
        if self.new_password != self.confirm_password:
            raise ValueError("passwords do not match")
        if self.new_password == self.current_password:
            raise ValueError("the new password must differ from the current one")
        check_password(self.new_password)
        return self


class ChangePinIn(ApiSchema):
    current_pin: str = Field(min_length=1, max_length=20)
    new_pin: str = Field(max_length=20)

    @field_validator("new_pin")
    @classmethod
    def _pin(cls, v: str) -> str:
        return check_pin(v)


class ProfileUpdateIn(ApiSchema):
    """Only these fields are editable. Identity fields (email, username, registration number,
    employee ID, role) cannot be changed here; unknown fields are rejected (extra=forbid)."""
    full_name: Optional[str] = Field(default=None, min_length=3, max_length=100)
    department: Optional[str] = Field(default=None, min_length=2, max_length=100)
    program: Optional[str] = None  # students only
    batch: Optional[str] = None  # students only
    section: Optional[str] = Field(default=None, max_length=20)  # students only; "" clears it

    @field_validator("full_name", "department")
    @classmethod
    def _c(cls, v):
        return _RegisterBase._c(v) if v is not None else v

    @field_validator("program")
    @classmethod
    def _p(cls, v):
        return StudentRegisterIn._p(v) if v is not None else v

    @field_validator("batch")
    @classmethod
    def _b(cls, v):
        return StudentRegisterIn._b(v) if v is not None else v

    @field_validator("section")
    @classmethod
    def _s(cls, v):
        if v is None:
            return None
        return StudentRegisterIn._s(v) or ""  # "" = clear


class DeleteAccountIn(ApiSchema):
    password: str = Field(min_length=1, max_length=128)


# ------------------------------------------------------------------ responses

class StudentOut(ApiSchema):
    registration_number: str
    program: str
    batch: str
    section: Optional[str]
    terms_version: str
    terms_accepted_at: datetime


class FacultyOut(ApiSchema):
    employee_id: str


class UserOut(ApiSchema):
    id: str
    role: Literal["student", "faculty"]
    full_name: str
    email: str
    username: str
    department: str
    email_verified: bool
    created_at: datetime
    student: Optional[StudentOut] = None
    faculty: Optional[FacultyOut] = None


class TokensOut(ApiSchema):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    refresh_token: str
    refresh_expires_at: datetime
    remember_me: bool
    user: UserOut


class RegisteredOut(ApiSchema):
    user: UserOut
    verification_required: bool = True
    message: str


class MessageOut(ApiSchema):
    message: str
