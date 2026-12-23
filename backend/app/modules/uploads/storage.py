"""File content storage in MongoDB GridFS (bucket `upload_files`).

GridFS keeps the bytes next to their metadata in the same database (MongoDB Atlas included), so the API
and the Celery worker that processes uploads in Phase 04 read the same files without a shared disk.
Every stored file carries its owner in `metadata.user_id`.
"""
from __future__ import annotations

from typing import Any, BinaryIO, Optional

from gridfs import AsyncGridFSBucket
from gridfs.errors import NoFile

from database import get_db

BUCKET = "upload_files"
FILES = f"{BUCKET}.files"
CHUNKS = f"{BUCKET}.chunks"
CHUNK_SIZE = 255 * 1024


def bucket(db: Any = None) -> AsyncGridFSBucket:
    return AsyncGridFSBucket(db if db is not None else get_db(), bucket_name=BUCKET, chunk_size_bytes=CHUNK_SIZE)


async def put(file_id: str, f: BinaryIO, *, filename: str, metadata: dict) -> None:
    f.seek(0)
    await bucket().upload_from_stream_with_id(file_id, filename, f, metadata=metadata)


async def read_all(file_id: str, *, user_id: str) -> Optional[bytes]:
    """Owner-scoped read (used by tests now, by the AI worker in Phase 04)."""
    db = get_db()
    if await db[FILES].count_documents({"_id": file_id, "metadata.user_id": user_id}, limit=1) == 0:
        return None
    stream = await bucket(db).open_download_stream(file_id)
    return await stream.read()


async def delete(file_id: str) -> None:
    try:
        await bucket().delete(file_id)
    except NoFile:
        pass


async def purge_user(db: Any, user_id: str, *, session: Any = None) -> int:
    """Deletes every stored file of a user (account deletion). Works inside a transaction."""
    ids = [d["_id"] async for d in db[FILES].find({"metadata.user_id": user_id}, {"_id": 1}, session=session)]
    if ids:
        await db[CHUNKS].delete_many({"files_id": {"$in": ids}}, session=session)
        await db[FILES].delete_many({"_id": {"$in": ids}}, session=session)
    return len(ids)
