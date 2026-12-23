"""Multi-document ACID transactions.

MongoDB transactions need a replica set or a sharded cluster. MongoDB Atlas always provides
one; a local standalone `mongod` does not (start it with --replSet, see docker-compose.yml).

    async def replace(session):
        await versions.insert(new_version, session=session)
        await pointers.update(pointer_id, {"active_version_id": new_version.id}, scope=..., session=session)

    await run_in_transaction(replace)      # all-or-nothing; retried on transient errors
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, TypeVar

from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern

from .connection import DatabaseUnavailable, mongo

T = TypeVar("T")


class TransactionsUnsupported(DatabaseUnavailable):
    pass


async def supports_transactions() -> bool:
    """True for replica sets (incl. Atlas) and sharded clusters."""
    if mongo.client is None:
        raise DatabaseUnavailable("not connected")
    hello = await mongo.client.admin.command("hello")
    return bool(hello.get("setName")) or hello.get("msg") == "isdbgrid"


async def run_in_transaction(fn: Callable[[Any], Awaitable[T]]) -> T:
    """Run `fn(session)` inside a transaction (majority read/write concern).

    Commits when `fn` returns; aborts (rolls back every write) when it raises. Transient transaction
    errors and unknown commit results are retried by the driver's with_transaction()."""
    if mongo.client is None:
        raise DatabaseUnavailable("not connected")
    if not await supports_transactions():
        raise TransactionsUnsupported(
            "this MongoDB server is a standalone instance; transactions need a replica set "
            "(MongoDB Atlas, or start mongod with --replSet)")
    async with mongo.client.start_session() as session:
        return await session.with_transaction(
            fn, read_concern=ReadConcern("majority"), write_concern=WriteConcern("majority"))
