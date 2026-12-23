"""Shared fixtures.

Two kinds of tests:
  * unit tests        - no external services
  * integration tests - REAL MongoDB (marker `mongodb`, needs TEST_MONGODB_URI) and
                        REAL Redis/Celery (marker `redis`, needs TEST_REDIS_URL)
Integration tests are skipped with a clear reason when the variable is not set.
No in-memory MongoDB substitute is used anywhere in Phase 01.
"""
from __future__ import annotations

import os
import secrets
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

os.environ["APP_ENV"] = "test"

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from database import ensure_schema, mongo  # noqa: E402

TEST_MONGODB_URI = os.getenv("TEST_MONGODB_URI", "")
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "")

requires_mongodb = pytest.mark.skipif(not TEST_MONGODB_URI, reason="set TEST_MONGODB_URI to a real MongoDB / Atlas")
requires_redis = pytest.mark.skipif(not TEST_REDIS_URL, reason="set TEST_REDIS_URL to a real Redis server")


def make_settings(**over) -> Settings:
    base = dict(app_env="test", mongodb_uri="", mongodb_required=False, jwt_secret=secrets.token_urlsafe(48),
                log_level="WARNING", mongodb_timeout_ms=1500, email_backend="memory", rate_limit_enabled=False)
    if over.get("app_env") == "production":  # production requires real email delivery
        base.update(email_backend="smtp", smtp_host="smtp.invalid")
    base.update(over)
    return Settings(_env_file=None, **base)


@asynccontextmanager
async def running_app(settings: Settings, connect_db: bool = True):
    """Run the app's lifespan (startup/shutdown) and yield an HTTP client bound to it."""
    app = create_app(settings, connect_db=connect_db)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield app, c


@pytest_asyncio.fixture
async def client():
    """App without a database (unit tests)."""
    async with running_app(make_settings(), connect_db=False) as (_, c):
        yield c


@pytest_asyncio.fixture
async def real_db():
    """A fresh, uniquely named database on the real MongoDB; dropped afterwards."""
    if not TEST_MONGODB_URI:
        pytest.skip("set TEST_MONGODB_URI to a real MongoDB / Atlas")
    name = f"sta_p01_{uuid.uuid4().hex[:10]}"
    db = await mongo.connect(TEST_MONGODB_URI, name, timeout_ms=5000)
    await ensure_schema(db)
    try:
        yield db
    finally:
        await mongo.client.drop_database(name)
        await mongo.close()


@pytest_asyncio.fixture
async def db_app():
    """The full app connected to a fresh database on the real MongoDB."""
    if not TEST_MONGODB_URI:
        pytest.skip("set TEST_MONGODB_URI to a real MongoDB / Atlas")
    name = f"sta_p01_{uuid.uuid4().hex[:10]}"
    s = make_settings(mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True, mongodb_timeout_ms=5000)
    async with running_app(s) as (app, c):
        yield app, c
        await mongo.client.drop_database(name)
