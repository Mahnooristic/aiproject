"""Health checks.

GET /health          liveness: the process is up (no dependencies touched)
GET /health/ready    readiness: MongoDB reachable (required); Redis / Celery when configured
GET /health/info     build and runtime information
POST /system/db-selftest   insert -> read -> update -> delete round trip (disabled in production
                          unless ENABLE_DIAGNOSTICS=true)
"""
from __future__ import annotations

import os
import platform
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import ai_engine
from database import C, Repository, mongo
from database.base_model import MongoModel

from ..core.errors import ForbiddenError, ServiceUnavailableError
from ..schemas.common import ApiResponse, ApiSchema, ok
from ..services.infra import celery_workers, redis_ping

router = APIRouter(tags=["health"])
STARTED = time.time()


class ComponentStatus(ApiSchema):
    status: str  # ok | down | disabled
    latency_ms: float | None = None
    detail: str | None = None


class ReadyStatus(ApiSchema):
    status: str  # ready | degraded | not_ready
    components: dict[str, ComponentStatus]


@router.get("/health", response_model=ApiResponse[dict])
async def liveness():
    return ok({"status": "alive"})


@router.get("/health/ready", response_model=ApiResponse[ReadyStatus])
async def readiness(request: Request):
    s = request.app.state.settings
    comps: dict[str, ComponentStatus] = {}
    db_ok, db_ms = await mongo.ping()
    comps["mongodb"] = ComponentStatus(status="ok" if db_ok else "down", latency_ms=db_ms,
                                       detail=None if db_ok else "MongoDB unreachable or not connected")
    if s.redis_url:
        r_ok, r_ms, r_err = await redis_ping(s.redis_url)
        comps["redis"] = ComponentStatus(status="ok" if r_ok else "down", latency_ms=r_ms, detail=r_err)
    else:
        comps["redis"] = ComponentStatus(status="disabled")
    if s.celery_enabled:
        n, err = await celery_workers(s.redis_url)
        comps["celery"] = ComponentStatus(status="ok" if n else "down", detail=err or f"{n} worker(s)")
    else:
        comps["celery"] = ComponentStatus(status="disabled")
    if not db_ok:
        overall = "not_ready"
    elif any(c.status == "down" for c in comps.values()):
        overall = "degraded"
    else:
        overall = "ready"
    body = ok(ReadyStatus(status=overall, components=comps))
    return JSONResponse(status_code=200 if db_ok else 503, content=body.model_dump(mode="json"))


@router.get("/health/info", response_model=ApiResponse[dict])
async def info(request: Request):
    s = request.app.state.settings
    return ok({
        "name": s.app_name, "version": s.app_version, "environment": s.app_env, "ai_engine": ai_engine.__version__,
        "python": platform.python_version(), "uptime_s": round(time.time() - STARTED, 1),
        "git_sha": os.getenv("GIT_SHA"), "docs_enabled": s.docs_enabled, "api_prefix": s.api_prefix,
        # Host and database name are only shown outside production (no infrastructure disclosure).
        "database": {"connected": mongo.connected} if s.is_production else
                    {"connected": mongo.connected, "uri": mongo.uri_redacted, "name": s.mongodb_db},
    })


class SystemCheck(MongoModel):
    check_key: str
    value: int = 0
    note: str = ""
    expires_at: datetime


diagnostics = APIRouter(tags=["system"])


@diagnostics.post("/system/db-selftest", response_model=ApiResponse[dict])
async def db_selftest(request: Request):
    s = request.app.state.settings
    if s.is_production and not s.enable_diagnostics:
        raise ForbiddenError("diagnostics are disabled in production")
    if not mongo.connected:
        raise ServiceUnavailableError("MongoDB is not connected")
    repo = Repository(C.SYSTEM_CHECKS, SystemCheck)
    steps: dict[str, float] = {}
    t = time.perf_counter()
    doc = await repo.insert(SystemCheck(check_key=f"selftest-{os.urandom(6).hex()}", value=1, note="insert",
                                        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)))
    steps["insert_ms"] = round((time.perf_counter() - t) * 1000, 2)
    t = time.perf_counter()
    read = await repo.get(doc.id)
    steps["read_ms"] = round((time.perf_counter() - t) * 1000, 2)
    t = time.perf_counter()
    upd = await repo.update(doc.id, {"value": 2, "note": "updated"})
    steps["update_ms"] = round((time.perf_counter() - t) * 1000, 2)
    t = time.perf_counter()
    deleted = await repo.delete(doc.id)
    steps["delete_ms"] = round((time.perf_counter() - t) * 1000, 2)
    gone = await repo.get(doc.id) is None
    passed = bool(read and read.value == 1 and upd and upd.value == 2 and deleted and gone)
    return ok({"passed": passed, "steps": steps, "server": await mongo.server_info()})
