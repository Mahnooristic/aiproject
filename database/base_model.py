"""Pydantic base model for MongoDB documents.

* `id` maps to Mongo's `_id` (string UUID hex, so ids are portable and safe in URLs).
* `created_at` / `updated_at` are timezone-aware UTC datetimes.
* `to_mongo()` / `from_mongo()` convert between the model and the stored document.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T", bound="MongoModel")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class MongoModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore", validate_assignment=True)

    id: str = Field(default_factory=new_id, alias="_id")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def to_mongo(self, *, exclude: Optional[set[str]] = None) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude=exclude or set(), mode="python")

    @classmethod
    def from_mongo(cls: type[T], doc: Optional[dict[str, Any]]) -> Optional[T]:
        if doc is None:
            return None
        return cls.model_validate(doc)


class OwnedModel(MongoModel):
    """Base for every personal document. `user_id` always comes from the authenticated token."""
    user_id: str = Field(min_length=1)
