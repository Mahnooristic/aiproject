"""Verify the MongoDB connection configured in .env (Atlas or local): connect, create schema,
then insert -> read -> update -> delete a document. Exit code 0 = everything works.

    python backend/scripts/check_mongodb.py
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.core.config import get_settings  # noqa: E402
from database import C, DatabaseUnavailable, MongoModel, Repository, ensure_schema, mongo  # noqa: E402


class Probe(MongoModel):
    check_key: str
    value: int
    expires_at: datetime


async def main() -> int:
    s = get_settings()
    try:
        db = await mongo.connect(s.mongodb_uri, s.mongodb_db, timeout_ms=s.mongodb_timeout_ms)
    except DatabaseUnavailable as e:
        print("FAILED:", e)
        return 1
    info = await mongo.server_info()
    print(f"connected: {mongo.uri_redacted}  db={s.mongodb_db}  server={info['version']}")
    print("schema:", await ensure_schema(db))
    repo = Repository(C.SYSTEM_CHECKS, Probe)
    p = await repo.insert(Probe(check_key=f"check-{datetime.now().timestamp()}", value=1,
                                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
    print("insert ok:", p.id)
    assert (await repo.get(p.id)).value == 1
    print("read   ok")
    assert (await repo.update(p.id, {"value": 2})).value == 2
    print("update ok")
    assert await repo.delete(p.id) and await repo.get(p.id) is None
    print("delete ok")
    await mongo.close()
    print("MongoDB is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
