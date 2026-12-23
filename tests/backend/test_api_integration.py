"""The running API connected to real services."""
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from ..conftest import TEST_MONGODB_URI, TEST_REDIS_URL, make_settings, requires_mongodb, requires_redis, running_app

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.mongodb
async def test_ready_with_real_mongodb(db_app):
    _, c = db_app
    r = await c.get("/health/ready")
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["status"] == "ready" and d["components"]["mongodb"]["status"] == "ok"
    assert d["components"]["mongodb"]["latency_ms"] >= 0
    info = (await c.get("/health/info")).json()["data"]
    assert info["database"]["connected"] is True and "***" not in info["database"]["uri"] or "@" in TEST_MONGODB_URI


@pytest.mark.mongodb
async def test_db_selftest_crud_through_api(db_app):
    _, c = db_app
    r = await c.post("/system/db-selftest")
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["passed"] is True and set(d["steps"]) == {"insert_ms", "read_ms", "update_ms", "delete_ms"}


@requires_mongodb
@pytest.mark.mongodb
async def test_selftest_forbidden_in_production():
    name = f"sta_p01_{uuid.uuid4().hex[:8]}"
    s = make_settings(app_env="production", mongodb_uri=TEST_MONGODB_URI, mongodb_db=name, mongodb_required=True)
    from database import mongo
    async with running_app(s) as (_, c):
        r = await c.post("/system/db-selftest")
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
        await mongo.client.drop_database(name)


@requires_redis
@pytest.mark.redis
async def test_ready_reports_redis():
    async with running_app(make_settings(redis_url=TEST_REDIS_URL), connect_db=False) as (_, c):
        d = (await c.get("/health/ready")).json()["data"]
        assert d["components"]["redis"]["status"] == "ok"
    async with running_app(make_settings(redis_url="redis://127.0.0.1:1/0"), connect_db=False) as (_, c):
        d = (await c.get("/health/ready")).json()["data"]
        assert d["components"]["redis"]["status"] == "down"


@requires_redis
@pytest.mark.redis
def test_celery_worker_round_trip():
    """Starts a real Celery worker on the test Redis and runs the system.ping task."""
    env = {**os.environ, "REDIS_URL": TEST_REDIS_URL, "APP_ENV": "test", "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'backend'}"}
    worker = subprocess.Popen(
        [sys.executable, "-m", "celery", "-A", "app.workers.celery_app", "worker", "--pool=solo", "--loglevel=warning",
         "-n", f"p01test-{uuid.uuid4().hex[:6]}@%h"],
        cwd=ROOT / "backend", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        code = (
            "import sys; sys.path[:0]=[r'%s', r'%s'];"
            "from app.workers.celery_app import celery_app, ping_task;"
            "import time\n"
            "for _ in range(60):\n"
            "    if celery_app.control.ping(timeout=0.5): break\n"
            "    time.sleep(0.5)\n"
            "r = ping_task.delay('phase01'); print(r.get(timeout=20)['reply'], r.get()['payload'])"
        ) % (ROOT, ROOT / "backend")
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        assert out.stdout.strip().splitlines()[-1] == "pong phase01", out.stderr[-2000:]

        # /health/ready must see the worker through the app's own REDIS_URL
        import asyncio

        async def ready():
            async with running_app(make_settings(redis_url=TEST_REDIS_URL, celery_enabled=True), connect_db=False) as (_, c):
                return (await c.get("/health/ready")).json()["data"]["components"]
        comps = asyncio.run(ready())
        assert comps["celery"]["status"] == "ok" and comps["celery"]["detail"].endswith("worker(s)"), comps
        assert comps["redis"]["status"] == "ok"
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
        time.sleep(0.2)
