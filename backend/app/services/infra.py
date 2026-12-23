"""Infrastructure checks: Redis and Celery (both optional; MongoDB is mandatory)."""
from __future__ import annotations

import asyncio
import functools
import time
from typing import Optional


async def redis_ping(url: str, timeout: float = 2.0) -> tuple[bool, Optional[float], Optional[str]]:
    if not url:
        return False, None, "not configured"
    import redis.asyncio as redis

    r = redis.from_url(url, socket_connect_timeout=timeout, socket_timeout=timeout)
    t = time.perf_counter()
    try:
        await r.ping()
        return True, round((time.perf_counter() - t) * 1000, 2), None
    except Exception as e:
        return False, None, type(e).__name__
    finally:
        await r.aclose()


@functools.lru_cache(maxsize=8)
def _probe_app(broker_url: str):
    """A minimal Celery app bound to `broker_url`, used only for control broadcasts.

    (Passing a connection to control.ping is not enough: Celery still listens for the replies on the
    app's default broker, so the probe must be an app configured with the right broker.)"""
    from celery import Celery

    return Celery("sta-probe", broker=broker_url, set_as_current=False)


async def celery_workers(broker_url: str, timeout: float = 1.5) -> tuple[int, Optional[str]]:
    """Number of Celery workers answering a broadcast ping on THIS app's broker (REDIS_URL)."""
    def _ping():
        return _probe_app(broker_url).control.ping(timeout=timeout) or []

    try:
        replies = await asyncio.to_thread(_ping)
        return len(replies), None
    except Exception as e:
        return 0, type(e).__name__
