"""Common API response structures.

Success:  {"success": true,  "data": {...}, "error": null, "meta": {"request_id": "...", "timestamp": "..."}}
Failure:  {"success": false, "data": null, "error": {"code": "not_found", "message": "...", "details": [...]}, "meta": {...}}
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from ..core.logging import request_id_var

T = TypeVar("T")


class ApiSchema(BaseModel):
    """Base for request/response schemas: strict about unknown request fields."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResponseMeta(BaseModel):
    request_id: str = Field(default_factory=lambda: request_id_var.get())
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ErrorDetail(BaseModel):
    field: Optional[str] = None
    message: str
    type: Optional[str] = None


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = []


class ApiResponse(BaseModel, Generic[T]):
    success: bool = True
    data: Optional[T] = None
    error: Optional[ErrorBody] = None
    meta: ResponseMeta = Field(default_factory=ResponseMeta)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 50


def ok(data: T) -> ApiResponse[T]:
    return ApiResponse[T](success=True, data=data)
