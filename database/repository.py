"""Generic async repository (create / read / update / delete) for MongoModel documents.

`scope` is merged into EVERY query. Later phases pass {"user_id": <id from JWT>} so a
repository call can never read or modify another user's documents.
"""
from __future__ import annotations

from typing import Any, Generic, Optional, TypeVar

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .base_model import MongoModel, utcnow
from .connection import get_db

M = TypeVar("M", bound=MongoModel)


class DuplicateDocument(Exception):
    """Unique index violation. `fields` names the conflicting key(s), e.g. ["email"]."""

    def __init__(self, message: str, fields: list[str] | None = None) -> None:
        super().__init__(message)
        self.fields = fields or []


def _dup_fields(e: DuplicateKeyError) -> list[str]:
    d = e.details or {}
    if d.get("keyPattern"):
        return list(d["keyPattern"].keys())
    if d.get("keyValue"):
        return list(d["keyValue"].keys())
    return []


class Repository(Generic[M]):
    def __init__(self, collection: str, model: type[M], db: Any = None) -> None:
        self.collection_name = collection
        self.model = model
        self._db = db

    @property
    def col(self):
        return (self._db if self._db is not None else get_db())[self.collection_name]

    @staticmethod
    def _q(query: Optional[dict], scope: Optional[dict]) -> dict:
        q = dict(query or {})
        if scope:
            for k, v in scope.items():
                if k in q and q[k] != v:  # caller tried to widen/override the scope
                    return {"_id": {"$exists": False}}
                q[k] = v
        return q

    async def insert(self, obj: M, *, session: Any = None) -> M:
        try:
            await self.col.insert_one(obj.to_mongo(), session=session)
        except DuplicateKeyError as e:
            raise DuplicateDocument(str(e), _dup_fields(e)) from e
        return obj

    async def get(self, id: str, *, scope: Optional[dict] = None, session: Any = None) -> Optional[M]:
        return self.model.from_mongo(await self.col.find_one(self._q({"_id": id}, scope), session=session))

    async def find(self, query: Optional[dict] = None, *, scope: Optional[dict] = None, sort: Optional[list] = None,
                   limit: int = 100, skip: int = 0, session: Any = None) -> list[M]:
        cur = self.col.find(self._q(query, scope), session=session)
        if sort:
            cur = cur.sort(sort)
        cur = cur.skip(skip).limit(limit)
        return [self.model.from_mongo(d) async for d in cur]

    async def count(self, query: Optional[dict] = None, *, scope: Optional[dict] = None, session: Any = None) -> int:
        return await self.col.count_documents(self._q(query, scope), session=session)

    async def update(self, id: str, changes: dict, *, scope: Optional[dict] = None, session: Any = None) -> Optional[M]:
        """Partial update ($set). Protected fields cannot be changed. Returns the updated document."""
        changes = {k: v for k, v in changes.items() if k not in {"_id", "id", "created_at", "user_id"}}
        changes["updated_at"] = utcnow()
        doc = await self.col.find_one_and_update(self._q({"_id": id}, scope), {"$set": changes},
                                                 return_document=ReturnDocument.AFTER, session=session)
        return self.model.from_mongo(doc)

    async def delete(self, id: str, *, scope: Optional[dict] = None, session: Any = None) -> bool:
        res = await self.col.delete_one(self._q({"_id": id}, scope), session=session)
        return res.deleted_count == 1

    async def delete_many(self, query: dict, *, scope: Optional[dict] = None, session: Any = None) -> int:
        res = await self.col.delete_many(self._q(query, scope), session=session)
        return res.deleted_count
