"""Create (or update) every MongoDB collection, JSON-schema validator and index of Smart Timetable AI.

Idempotent: safe to run again after an upgrade. The API also runs the same step at start-up
(database.indexes.ensure_schema); use this script to prepare a database before the first deployment, or to
check what exists.

    python backend/scripts/create_indexes.py                      # uses MONGODB_URI / MONGODB_DB from .env
    python backend/scripts/create_indexes.py --uri mongodb://... --db smart_timetable
    python backend/scripts/create_indexes.py --list               # also print every index
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from database import DatabaseUnavailable, ensure_schema, mongo  # noqa: E402
from database.indexes import INDEXES  # noqa: E402


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--uri", help="MongoDB URI (default: MONGODB_URI from the environment / .env)")
    ap.add_argument("--db", help="database name (default: MONGODB_DB)")
    ap.add_argument("--no-validators", action="store_true", help="indexes only (no JSON-schema validators)")
    ap.add_argument("--list", action="store_true", help="print the indexes of every collection afterwards")
    a = ap.parse_args(argv)
    uri, name = a.uri, a.db
    if not uri or not name:
        from app.core.config import get_settings

        s = get_settings()
        uri, name = uri or s.mongodb_uri, name or s.mongodb_db
    try:
        db = await mongo.connect(uri, name, timeout_ms=10000)
    except DatabaseUnavailable as e:
        print("FAILED:", e)
        return 1
    print(f"connected: {mongo.uri_redacted}  db={name}")
    result = await ensure_schema(db, apply_validators=not a.no_validators)
    print("schema:", result)
    if a.list:
        for coll in sorted(INDEXES):
            names = [ix["name"] async for ix in await db[coll].list_indexes()]
            print(f"  {coll}: {', '.join(sorted(names))}")
    await mongo.close()
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
