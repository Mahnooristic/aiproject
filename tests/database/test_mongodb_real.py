"""Integration tests against a REAL MongoDB server (local mongod or MongoDB Atlas).

    TEST_MONGODB_URI="mongodb+srv://user:pass@cluster.mongodb.net/?retryWrites=true&w=majority" pytest -m mongodb
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from pymongo.errors import WriteError

from database import C, DuplicateDocument, OwnedModel, Repository, ensure_schema, mongo

pytestmark = pytest.mark.mongodb


class Note(OwnedModel):
    title: str
    priority: int = 0


async def test_connection_ping_and_server_info(real_db):
    ok, ms = await mongo.ping()
    assert ok and ms is not None
    info = await mongo.server_info()
    assert info["version"]
    assert (await real_db.command("ping"))["ok"] == 1


async def test_crud_insert_read_update_delete(real_db):
    repo = Repository("notes", Note)
    n = await repo.insert(Note(user_id="u1", title="first", priority=1))           # insert
    raw = await real_db.notes.find_one({"_id": n.id})
    assert raw["title"] == "first" and raw["user_id"] == "u1"

    got = await repo.get(n.id)                                                       # read
    assert got.title == "first" and got.created_at.tzinfo is not None

    before = got.updated_at
    await asyncio.sleep(0.01)
    upd = await repo.update(n.id, {"title": "edited", "priority": 5})                # update
    assert (upd.title, upd.priority) == ("edited", 5) and upd.updated_at > before
    assert (await real_db.notes.find_one({"_id": n.id}))["title"] == "edited"

    assert await repo.delete(n.id) is True                                           # delete
    assert await repo.get(n.id) is None and await real_db.notes.count_documents({}) == 0
    assert await repo.delete(n.id) is False


async def test_protected_fields_cannot_be_updated(real_db):
    repo = Repository("notes", Note)
    n = await repo.insert(Note(user_id="u1", title="x"))
    upd = await repo.update(n.id, {"user_id": "u2", "_id": "hijack", "created_at": datetime(2000, 1, 1, tzinfo=timezone.utc)})
    assert upd.user_id == "u1" and upd.id == n.id and upd.created_at.year != 2000


async def test_find_count_sort_paginate(real_db):
    repo = Repository("notes", Note)
    for i in range(12):
        await repo.insert(Note(user_id="u1", title=f"t{i:02d}", priority=i % 3))
    assert await repo.count() == 12
    assert await repo.count({"priority": 0}) == 4
    page = await repo.find(sort=[("title", 1)], skip=5, limit=3)
    assert [p.title for p in page] == ["t05", "t06", "t07"]


async def test_owner_scope_isolation(real_db):
    repo = Repository("notes", Note)
    a = await repo.insert(Note(user_id="alice", title="alice's"))
    b = await repo.insert(Note(user_id="bob", title="bob's"))
    alice = {"user_id": "alice"}
    assert (await repo.get(a.id, scope=alice)).title == "alice's"
    assert await repo.get(b.id, scope=alice) is None                       # cannot read
    assert await repo.update(b.id, {"title": "pwned"}, scope=alice) is None  # cannot update
    assert await repo.delete(b.id, scope=alice) is False                   # cannot delete
    assert [n.title for n in await repo.find(scope=alice)] == ["alice's"]
    assert await repo.find({"user_id": "bob"}, scope=alice) == []          # cannot widen the scope
    assert (await repo.get(b.id)).title == "bob's"


async def test_schema_indexes_validator_and_ttl(real_db):
    again = await ensure_schema(real_db)  # idempotent
    assert again[C.SYSTEM_CHECKS] == 2
    idx = await real_db[C.SYSTEM_CHECKS].index_information()
    assert any(v.get("unique") and v["key"] == [("check_key", 1)] for v in idx.values())
    assert any("expireAfterSeconds" in v for v in idx.values())
    with pytest.raises(WriteError):  # $jsonSchema validator enforced by the real server
        await real_db[C.SYSTEM_CHECKS].insert_one({"_id": "x", "check_key": 42, "created_at": datetime.now(timezone.utc)})


async def test_unique_index_duplicate(real_db):
    class Check(OwnedModel):
        check_key: str
        expires_at: datetime

    repo = Repository(C.SYSTEM_CHECKS, Check)
    exp = datetime.now(timezone.utc) + timedelta(minutes=5)
    await repo.insert(Check(user_id="u", check_key="same", expires_at=exp))
    with pytest.raises(DuplicateDocument):
        await repo.insert(Check(user_id="u", check_key="same", expires_at=exp))


async def test_concurrent_writes(real_db):
    repo = Repository("notes", Note)
    await asyncio.gather(*(repo.insert(Note(user_id=f"u{i % 5}", title=str(i))) for i in range(100)))
    assert await repo.count() == 100
    assert await repo.count(scope={"user_id": "u3"}) == 20
