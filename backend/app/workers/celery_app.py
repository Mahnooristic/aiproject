"""Celery application for heavy background work (document validation from Phase 04 on).

    celery -A app.workers.celery_app worker --loglevel=info        (run from backend/)
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache

from celery import Celery

from ..core.config import get_settings

_s = get_settings()
_broker = _s.redis_url or "redis://localhost:6379/0"

celery_app = Celery("smart_timetable", broker=_broker, backend=_broker)
celery_app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=1800,  # validation + extraction of a large scan (EXTRACTION_TIMEOUT_SECONDS 1500)
    task_soft_time_limit=1740,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
)


@lru_cache(maxsize=4)
def sender_for(broker_url: str) -> Celery:
    """A Celery client bound to an explicit broker, for the API process: tasks must go to the broker in the
    app's own Settings (REDIS_URL), not to whatever the process environment held at import time."""
    app = Celery("smart_timetable", broker=broker_url, backend=broker_url)
    app.conf.update(celery_app.conf)
    app.conf.broker_url = broker_url
    app.conf.result_backend = broker_url
    return app


@celery_app.task(name="system.ping")
def ping_task(payload: str = "ping") -> dict:
    """Round-trip check used by tests and diagnostics."""
    return {"reply": "pong", "payload": payload, "at": datetime.now(timezone.utc).isoformat()}


@celery_app.task(name="uploads.validate", acks_late=True)
def validate_upload_task(upload_id: str, attempt: int) -> dict:
    """Runs document validation and, for a valid timetable, extraction for a claimed upload (same code as the
    in-process path). The task name is kept from Phase 04 so queued tasks of a running deployment still work."""
    import asyncio

    from database import mongo

    from ..modules.uploads.processing import run_by_id

    async def job() -> str | None:
        await mongo.connect(_s.mongodb_uri, _s.mongodb_db, timeout_ms=_s.mongodb_timeout_ms)
        try:
            return await run_by_id(_s, upload_id, attempt)
        finally:
            await mongo.close()

    return {"upload_id": upload_id, "status": asyncio.run(job())}
