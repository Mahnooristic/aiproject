"""Multi-document transactions on a REAL replica set (MongoDB Atlas, or local mongod --replSet).

The pattern under test is the one later phases use to replace a user's timetable atomically:
insert the new version AND move the user's active pointer, all-or-nothing.
"""
import pytest

from database import OwnedModel, Repository, mongo, run_in_transaction, supports_transactions

pytestmark = pytest.mark.mongodb


class Version(OwnedModel):
    label: str


class Pointer(OwnedModel):
    active_version_id: str


async def _setup(real_db):
    if not await supports_transactions():
        pytest.skip("TEST_MONGODB_URI points to a standalone mongod; transactions need a replica set (Atlas or --replSet)")
    versions, pointers = Repository("t_versions", Version), Repository("t_pointers", Pointer)
    # collections must exist before use inside a transaction on older servers
    await real_db.create_collection("t_versions")
    await real_db.create_collection("t_pointers")
    v3 = await versions.insert(Version(user_id="alice", label="V-3"))
    ptr = await pointers.insert(Pointer(user_id="alice", active_version_id=v3.id))
    return versions, pointers, v3, ptr


async def test_commit_applies_all_writes(real_db):
    versions, pointers, v3, ptr = await _setup(real_db)

    async def replace(session):
        v4 = await versions.insert(Version(user_id="alice", label="V-4"), session=session)
        await pointers.update(ptr.id, {"active_version_id": v4.id}, scope={"user_id": "alice"}, session=session)
        return v4

    v4 = await run_in_transaction(replace)
    assert (await pointers.get(ptr.id)).active_version_id == v4.id
    assert await versions.count({"user_id": "alice"}) == 2


async def test_failure_rolls_back_every_write(real_db):
    versions, pointers, v3, ptr = await _setup(real_db)

    async def replace_then_fail(session):
        v4 = await versions.insert(Version(user_id="alice", label="V-4"), session=session)
        await pointers.update(ptr.id, {"active_version_id": v4.id}, scope={"user_id": "alice"}, session=session)
        raise RuntimeError("extraction failed after the writes")

    with pytest.raises(RuntimeError):
        await run_in_transaction(replace_then_fail)
    # The user still has a valid active timetable: nothing from the failed attempt is visible.
    assert (await pointers.get(ptr.id)).active_version_id == v3.id
    assert [v.label for v in await versions.find({"user_id": "alice"})] == ["V-3"]


async def test_uncommitted_writes_are_invisible_outside_the_transaction(real_db):
    versions, pointers, v3, ptr = await _setup(real_db)
    seen_outside = {}

    async def body(session):
        await versions.insert(Version(user_id="alice", label="V-4"), session=session)
        seen_outside["count"] = await versions.count({"user_id": "alice"})  # no session = outside
        seen_outside["inside"] = await versions.count({"user_id": "alice"}, session=session)

    await run_in_transaction(body)
    assert seen_outside == {"count": 1, "inside": 2}
    assert await versions.count({"user_id": "alice"}) == 2


async def test_server_reports_transaction_support(real_db):
    hello = await mongo.client.admin.command("hello")
    assert (await supports_transactions()) == bool(hello.get("setName") or hello.get("msg") == "isdbgrid")


@pytest.mark.skipif(not __import__("os").getenv("TEST_MONGODB_STANDALONE_URI"),
                    reason="set TEST_MONGODB_STANDALONE_URI to a standalone mongod to test the refusal path")
async def test_standalone_server_refuses_transactions_clearly():
    import os

    from database import TransactionsUnsupported
    await mongo.connect(os.environ["TEST_MONGODB_STANDALONE_URI"], "sta_p01_standalone", timeout_ms=3000)
    try:
        assert await supports_transactions() is False
        with pytest.raises(TransactionsUnsupported, match="replica set"):
            await run_in_transaction(lambda s: None)
    finally:
        await mongo.close()
