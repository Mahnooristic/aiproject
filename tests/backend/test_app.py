"""API foundation without a database: envelope, errors, request ids, health, startup validation."""
import json
import logging

import httpx
import pytest
from fastapi import APIRouter
from pydantic import BaseModel

from app.core.errors import ConflictError
from app.core.logging import JsonFormatter, RequestIdFilter, request_id_var
from app.main import create_app

from ..conftest import make_settings, running_app


def _envelope_ok(body: dict):
    assert set(body) == {"success", "data", "error", "meta"}
    assert body["meta"]["request_id"] and body["meta"]["timestamp"]


async def test_liveness(client):
    r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    _envelope_ok(body)
    assert body["success"] is True and body["data"] == {"status": "alive"} and body["error"] is None


async def test_request_id_generated_and_propagated(client):
    r = await client.get("/health")
    rid = r.headers["x-request-id"]
    assert len(rid) == 32 and r.json()["meta"]["request_id"] == rid
    assert "x-response-time-ms" in r.headers
    r = await client.get("/health", headers={"X-Request-ID": "mobile-req-12345678"})
    assert r.headers["x-request-id"] == "mobile-req-12345678" == r.json()["meta"]["request_id"]
    r = await client.get("/health", headers={"X-Request-ID": "bad id\n<script>"})
    assert r.headers["x-request-id"] != "bad id\n<script>" and len(r.headers["x-request-id"]) == 32


async def test_not_found_and_method_not_allowed_use_envelope(client):
    r = await client.get("/does-not-exist")
    assert r.status_code == 404
    b = r.json()
    _envelope_ok(b)
    assert b["success"] is False and b["data"] is None and b["error"]["code"] == "not_found"
    r = await client.delete("/health")
    assert r.status_code == 405 and r.json()["error"]["code"] == "method_not_allowed"


class Item(BaseModel):
    name: str
    qty: int


def _app_with_test_routes():
    app = create_app(make_settings(), connect_db=False)
    r = APIRouter()

    @r.post("/t/validate")
    async def v(item: Item):
        return {"ok": True}

    @r.get("/t/conflict")
    async def c():
        raise ConflictError("timetable changed meanwhile", details=[{"field": "version", "message": "stale"}])

    @r.get("/t/crash")
    async def crash():
        raise RuntimeError("secret internal detail")

    app.include_router(r)
    return app


async def test_validation_app_error_and_unhandled_errors():
    app = _app_with_test_routes()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t") as c:
        r = await c.post("/t/validate", json={"name": "x", "qty": "many"})
        assert r.status_code == 422
        e = r.json()["error"]
        assert e["code"] == "validation_error" and e["details"][0]["field"] == "qty"
        r = await c.get("/t/conflict")
        assert r.status_code == 409
        assert r.json()["error"] == {"code": "conflict", "message": "timetable changed meanwhile",
                                     "details": [{"field": "version", "message": "stale", "type": None}]}
        r = await c.get("/t/crash")
        assert r.status_code == 500
        body = r.json()
        assert body["error"]["code"] == "internal_error"
        assert "secret internal detail" not in r.text and body["meta"]["request_id"] == r.headers["x-request-id"]


async def test_ready_reports_not_ready_without_database(client):
    r = await client.get("/health/ready")
    assert r.status_code == 503
    d = r.json()["data"]
    assert d["status"] == "not_ready" and d["components"]["mongodb"]["status"] == "down"
    assert d["components"]["redis"]["status"] == "disabled"


async def test_info(client):
    d = (await client.get("/health/info")).json()["data"]
    assert d["name"] == "Smart Timetable AI" and d["environment"] == "test" and d["database"]["connected"] is False


async def test_selftest_requires_database(client):
    r = await client.post("/system/db-selftest")
    assert r.status_code == 503 and r.json()["error"]["code"] == "service_unavailable"


async def test_docs_disabled_in_production():
    s = make_settings(app_env="production", mongodb_uri="mongodb://x", mongodb_required=False)
    async with running_app(s, connect_db=False) as (_, c):
        assert (await c.get("/docs")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404
    async with running_app(make_settings(app_env="development"), connect_db=False) as (_, c):
        assert (await c.get("/openapi.json")).status_code == 200


async def test_startup_fails_fast_on_bad_config():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        async with running_app(make_settings(app_env="production", jwt_secret="change-me-please-change-me-please-123"), connect_db=False):
            pass


async def test_startup_fails_when_required_mongodb_unreachable():
    from database import DatabaseUnavailable
    s = make_settings(mongodb_uri="mongodb://127.0.0.1:1", mongodb_required=True, mongodb_timeout_ms=500)
    with pytest.raises(DatabaseUnavailable):
        async with running_app(s):
            pass


def test_json_log_format_has_request_id_and_extras():
    rec = logging.LogRecord("app.access", logging.INFO, __file__, 1, "GET %s", ("/health",), None)
    rec.status = 200
    tok = request_id_var.set("rid-123")
    try:
        RequestIdFilter().filter(rec)
    finally:
        request_id_var.reset(tok)
    d = json.loads(JsonFormatter().format(rec))
    assert d["msg"] == "GET /health" and d["request_id"] == "rid-123" and d["status"] == 200 and d["level"] == "INFO"


async def test_routes_match_master_prompt_paths(client):
    """Master prompt endpoints are unprefixed (/auth/login, /uploads, /timetable/me ...)."""
    from app.core.config import Settings
    assert Settings(_env_file=None).api_prefix == ""
    assert (await client.post("/system/db-selftest")).status_code == 503  # exists at the unprefixed path
    assert (await client.post("/api/v1/system/db-selftest")).status_code == 404


async def test_info_hides_database_location_in_production():
    s = make_settings(app_env="production", mongodb_uri="mongodb://x", mongodb_required=False)
    async with running_app(s, connect_db=False) as (_, c):
        db = (await c.get("/health/info")).json()["data"]["database"]
        assert db == {"connected": False}
    async with running_app(make_settings(app_env="development"), connect_db=False) as (_, c):
        assert "name" in (await c.get("/health/info")).json()["data"]["database"]


async def test_starts_without_mongodb_when_not_required():
    """MONGODB_REQUIRED=false: the app starts, and readiness honestly reports not_ready."""
    s = make_settings(mongodb_uri="mongodb://127.0.0.1:1", mongodb_required=False, mongodb_timeout_ms=400)
    async with running_app(s) as (_, c):
        assert (await c.get("/health")).status_code == 200
        r = await c.get("/health/ready")
        assert r.status_code == 503 and r.json()["data"]["status"] == "not_ready"
