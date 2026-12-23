"""MongoDB connection management (PyMongo Async), for MongoDB Atlas or self-hosted MongoDB.

One `MongoManager` per process. It is created at application startup from
MONGODB_URI, verified with a ping, and closed at shutdown.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Optional

from pymongo import AsyncMongoClient
from pymongo.errors import ConfigurationError, PyMongoError

log = logging.getLogger("database")


class DatabaseUnavailable(RuntimeError):
    """Raised when MongoDB cannot be reached or is not configured."""


def redact_uri(uri: str) -> str:
    """mongodb+srv://user:secret@host/... -> mongodb+srv://user:***@host/..."""
    return re.sub(r"(mongodb(?:\+srv)?://[^:/@]+):[^@]+@", r"\1:***@", uri or "")


def client_options(uri: str, app_name: str = "smart-timetable-ai", timeout_ms: int = 10000) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "tz_aware": True,
        "uuidRepresentation": "standard",
        "appname": app_name,
        "serverSelectionTimeoutMS": timeout_ms,
        "connectTimeoutMS": timeout_ms,
        "retryWrites": True,
        "maxPoolSize": 50,
    }
    if uri.startswith("mongodb+srv://"):
        opts["tls"] = True  # MongoDB Atlas always uses TLS
    return opts


class MongoManager:
    def __init__(self) -> None:
        self.client: Optional[AsyncMongoClient] = None
        self.db: Any = None
        self.uri_redacted: str = ""

    @property
    def connected(self) -> bool:
        return self.db is not None

    async def connect(self, uri: str, db_name: str, *, ping: bool = True, timeout_ms: int = 10000,
                      app_name: str = "smart-timetable-ai") -> Any:
        if not uri:
            raise DatabaseUnavailable("MONGODB_URI is not set")
        if not db_name:
            raise DatabaseUnavailable("MONGODB_DB is not set")
        self.uri_redacted = redact_uri(uri)
        if not uri.startswith(("mongodb://", "mongodb+srv://")):
            raise DatabaseUnavailable("invalid MONGODB_URI (must start with mongodb:// or mongodb+srv://)")
        try:
            client = AsyncMongoClient(uri, **client_options(uri, app_name, timeout_ms))
        except (ConfigurationError, ValueError) as e:
            raise DatabaseUnavailable(f"invalid MONGODB_URI ({e})") from e
        if ping:
            try:
                await client.admin.command("ping")
            except PyMongoError as e:
                await client.close()
                raise DatabaseUnavailable(
                    f"cannot reach MongoDB at {self.uri_redacted} ({type(e).__name__}). For Atlas check the "
                    "connection string, the database user's password and Network Access (IP allow-list)."
                ) from e
        self.client, self.db = client, client[db_name]
        log.info("connected to MongoDB %s db=%s", self.uri_redacted, db_name)
        return self.db

    async def ping(self) -> tuple[bool, Optional[float]]:
        """Returns (ok, round-trip milliseconds)."""
        if self.db is None:
            return False, None
        t = time.perf_counter()
        try:
            await self.db.command("ping")
            return True, round((time.perf_counter() - t) * 1000, 2)
        except PyMongoError:
            return False, None

    async def server_info(self) -> dict:
        if self.client is None:
            raise DatabaseUnavailable("not connected")
        info = await self.client.server_info()
        return {"version": info.get("version"), "git_version": info.get("gitVersion")}

    def get_db(self) -> Any:
        if self.db is None:
            raise DatabaseUnavailable("database not initialised")
        return self.db

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()
        self.client = self.db = None


mongo = MongoManager()


def get_db() -> Any:
    return mongo.get_db()
