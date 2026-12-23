"""Frontend <-> backend integration: the app's Dart decoding layer against a LIVE backend.

Starts real `uvicorn` servers (one connected to the real MongoDB, one whose MongoDB is down) and runs
mobile_app/packages/sta_core/test/backend_contract_test.dart against them with the real Dart SDK.

Needs: TEST_MONGODB_URI and a `dart` executable (on PATH or DART_BIN).
"""
from __future__ import annotations

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STA_CORE = ROOT / "mobile_app" / "packages" / "sta_core"
DART = os.getenv("DART_BIN") or shutil.which("dart")
MONGO = os.getenv("TEST_MONGODB_URI", "")

pytestmark = [
    pytest.mark.mongodb,
    pytest.mark.skipif(not DART, reason="needs the Dart SDK (dart on PATH or DART_BIN)"),
    pytest.mark.skipif(not MONGO, reason="set TEST_MONGODB_URI to a real MongoDB / Atlas"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, **env):
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        e = {k: v for k, v in os.environ.items() if not k.startswith(("MONGODB_", "REDIS_", "CELERY_"))}
        e.update({"APP_ENV": "development", "JWT_SECRET": secrets.token_urlsafe(48), "LOG_LEVEL": "WARNING",
                  "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'backend'}"}, **env)
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port)],
                                     cwd=ROOT / "backend", env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                urllib.request.urlopen(self.url + "/health", timeout=1)
                return
            except Exception:
                if self.proc.poll() is not None:
                    raise RuntimeError(self.proc.stdout.read().decode()[-2000:])
                time.sleep(0.3)
        raise RuntimeError("backend did not start")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _dart(url: str, mode: str, script: str = "test/backend_contract_test.dart", **extra) -> subprocess.CompletedProcess:
    env = {**os.environ, "STA_API_URL": url, "STA_EXPECT": mode, "PUB_CACHE": os.getenv("PUB_CACHE", "/tmp/pubcache"),
           **extra}
    subprocess.run([DART, "pub", "get", "--offline"], cwd=STA_CORE, env=env, capture_output=True, timeout=120)
    return subprocess.run([DART, "run", script], cwd=STA_CORE, env=env, capture_output=True, text=True, timeout=300)


def test_contract_with_database_up():
    db = f"sta_p01_{uuid.uuid4().hex[:8]}"
    srv = Server(MONGODB_URI=MONGO, MONGODB_DB=db, MONGODB_REQUIRED="true")
    try:
        out = _dart(srv.url, "db_up")
        print(out.stdout)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "0 failed" in out.stdout
    finally:
        srv.stop()
        from pymongo import MongoClient
        MongoClient(MONGO).drop_database(db)


def test_contract_with_database_down():
    srv = Server(MONGODB_URI="mongodb://127.0.0.1:1", MONGODB_REQUIRED="false", MONGODB_TIMEOUT_MS="500")
    try:
        out = _dart(srv.url, "db_down")
        print(out.stdout)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "0 failed" in out.stdout
    finally:
        srv.stop()


def test_auth_flows_of_the_app_against_live_backend(tmp_path):
    """Phase 02: the app's ApiSession (register, verify, login, expiry + rotation, reuse detection,
    concurrent refresh, clock skew, profile, password change, logout, reset, faculty, deletion)."""
    db = f"sta_p02_{uuid.uuid4().hex[:8]}"
    outbox = tmp_path / "outbox"
    srv = Server(MONGODB_URI=MONGO, MONGODB_DB=db, MONGODB_REQUIRED="true", EMAIL_BACKEND="file",
                 EMAIL_OUTBOX_DIR=str(outbox), ACCESS_TOKEN_TTL_SECONDS="5", RATE_LIMIT_ENABLED="false")
    try:
        out = _dart(srv.url, "auth", "test/auth_contract_test.dart", STA_OUTBOX_DIR=str(outbox), STA_ACCESS_TTL="5")
        print(out.stdout)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "0 failed" in out.stdout
    finally:
        srv.stop()
        from pymongo import MongoClient
        MongoClient(MONGO).drop_database(db)


def test_upload_flow_of_the_app_against_live_backend(tmp_path):
    """Phase 03: the app's upload path (ApiSession.uploadSharedFile over real HTTP) with every format, the
    real 80-page timetable PDF, progress, duplicates, size limit (with and without Content-Length), cancel,
    token expiry, isolation and the logged-out -> login -> resume flow; then MongoDB/GridFS is checked."""
    import json

    from tests.uploads.write_samples import write

    db = f"sta_p03_{uuid.uuid4().hex[:8]}"
    outbox, sdir, work = tmp_path / "outbox", tmp_path / "samples", tmp_path / "work"
    write(sdir)  # the same files a developer generates for manual runs (incl. the real 80-page PDF)
    srv = Server(MONGODB_URI=MONGO, MONGODB_DB=db, MONGODB_REQUIRED="true", EMAIL_BACKEND="file",
                 EMAIL_OUTBOX_DIR=str(outbox), ACCESS_TOKEN_TTL_SECONDS="5", RATE_LIMIT_ENABLED="false")
    try:
        out = _dart(srv.url, "uploads", "test/upload_contract_test.dart", STA_OUTBOX_DIR=str(outbox),
                    STA_SAMPLES_DIR=str(sdir), STA_WORK_DIR=str(work), STA_ACCESS_TTL="5")
        print(out.stdout)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "0 failed" in out.stdout
        assert "oversize_reset" not in out.stdout  # the server's 413 reached the client both times
        summary = json.loads(next(ln for ln in out.stdout.splitlines() if ln.startswith("SUMMARY "))[8:])

        from pymongo import MongoClient
        mdb = MongoClient(MONGO)[db]
        a = summary["a_user"]
        ids = summary["a_ids"]
        uploads = {u["_id"]: u for u in mdb.uploads.find({"user_id": a})}
        # 6 formats + file at the size limit + re-shared XLS; the cancelled XLS keeps its metadata
        assert set(uploads) == {ids[k] for k in ("pdf", "xlsx", "xls", "csv", "jpeg", "png", "at_limit", "xls_again")} | {
            summary["invalid_upload"], summary["uncertain_upload"]}
        # Phase 04: the verdicts the app showed are the ones stored
        assert uploads[ids["pdf"]]["status"] == "extracted" and uploads[ids["pdf"]]["validation"]["decision"] == "valid"
        # Phase 05: one shared extraction result per file content; B's upload of the same PDF reuses it
        assert uploads[ids["pdf"]]["extraction"]["lectures"] == 856
        assert mdb.extracted_timetables.count_documents({"_id": uploads[ids["pdf"]]["extraction_id"]}) == 1
        # Phase 06: the timetable the app confirmed is A's only active one; nobody else got one
        assert [t["_id"] for t in mdb.user_timetables.find({"status": "active"})] == [summary["a_timetable"]]
        assert mdb.user_timetables.find_one({"_id": summary["a_timetable"]})["user_id"] == a
        assert uploads[summary["invalid_upload"]]["status"] == "invalid"
        assert uploads[summary["invalid_upload"]]["validation_attempts"] == 2
        assert uploads[summary["uncertain_upload"]]["status"] == "needs_review"
        assert uploads[ids["xls"]]["status"] == "cancelled" and uploads[ids["xls"]]["gridfs_id"] is None
        assert uploads[ids["pdf"]]["source_app"] == "com.whatsapp" and uploads[ids["pdf"]]["size_bytes"] == 598478
        # nothing from the oversized, cancelled-mid-upload or refused files
        all_shas = {u["sha256"] for u in mdb.uploads.find()}
        assert summary["oversize_sha"] not in all_shas and summary["cancelled_sha"] not in all_shas
        # GridFS holds exactly the content of active uploads (no orphans from cancel / races / errors)
        active = {u["gridfs_id"] for u in mdb.uploads.find({"gridfs_id": {"$ne": None}})}
        assert {f["_id"] for f in mdb["upload_files.files"].find()} == active
        assert set(mdb["upload_files.chunks"].distinct("files_id")) == active
        # B's copy of the same PDF is separate and owned by B
        b_pdf = mdb.uploads.find_one({"_id": summary["b_pdf"]})
        assert b_pdf["user_id"] != a and b_pdf["sha256"] == uploads[ids["pdf"]]["sha256"]
    finally:
        srv.stop()
        from pymongo import MongoClient
        MongoClient(MONGO).drop_database(db)
