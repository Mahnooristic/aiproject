"""Fixed-window rate limiting per client IP (and optionally per account identifier).

Redis-backed when REDIS_URL is set (shared by all API instances), in-process otherwise.
"""
from __future__ import annotations

import time
from collections import defaultdict

from fastapi import Request

from .errors import AppError


class RateLimited(AppError):
    status_code, code = 429, "rate_limited"


class _Memory:
    def __init__(self) -> None:
        self.hits: dict[str, list[float]] = defaultdict(list)

    async def hit(self, key: str, limit: int, window: int) -> bool:
        now = time.monotonic()
        arr = [t for t in self.hits[key] if now - t < window]
        arr.append(now)
        self.hits[key] = arr
        return len(arr) <= limit


class _Redis:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self.r = redis.from_url(url)

    async def hit(self, key: str, limit: int, window: int) -> bool:
        k = f"sta:rl:{key}:{int(time.time() // window)}"
        n = await self.r.incr(k)
        if n == 1:
            await self.r.expire(k, window + 1)
        return n <= limit


_backends: dict[str, object] = {}


def _backend(redis_url: str):
    key = redis_url or "memory"
    if key not in _backends:
        _backends[key] = _Redis(redis_url) if redis_url else _Memory()
    return _backends[key]


def reset_memory() -> None:
    _backends.pop("memory", None)


async def enforce(request: Request, name: str, limit: int, window_s: int, identity: str | None = None,
                  per_ip: int | None = None) -> None:
    """`limit` applies to the identity and to the address. `per_ip` sets a separate, higher limit for the address:
    a campus or mobile network puts many people behind one."""
    s = request.app.state.settings
    if not s.rate_limit_enabled:
        return
    ip = request.client.host if request.client else "unknown"
    b = _backend(s.redis_url)
    if not await b.hit(f"{name}:ip:{ip}", per_ip or limit, window_s):
        raise RateLimited("too many requests; please wait and try again")
    if identity and not await b.hit(f"{name}:id:{identity.lower()}", limit, window_s):
        raise RateLimited("too many attempts for this account; please wait and try again")


def limit(name: str, limit_: int, window_s: int):
    """FastAPI dependency: per-IP limit."""
    async def dep(request: Request) -> None:
        await enforce(request, name, limit_, window_s)
    return dep
