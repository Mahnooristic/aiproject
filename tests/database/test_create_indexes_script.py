"""Phase 10: backend/scripts/create_indexes.py prepares a fresh REAL MongoDB database (collections, validators,
indexes), is idempotent, and leaves the same schema the API creates at start-up."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from pymongo import MongoClient

from database.indexes import INDEXES, VALIDATORS

from ..conftest import TEST_MONGODB_URI

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.mongodb,
              pytest.mark.skipif(not TEST_MONGODB_URI, reason="set TEST_MONGODB_URI to a real MongoDB / Atlas")]


def test_create_indexes_script_builds_the_whole_schema_and_is_idempotent():
    name = f"sta_idx_{uuid.uuid4().hex[:8]}"
    env = {**os.environ, "JWT_SECRET": os.urandom(32).hex()}
    cmd = [sys.executable, str(ROOT / "backend/scripts/create_indexes.py"), "--uri", TEST_MONGODB_URI, "--db", name]
    client = MongoClient(TEST_MONGODB_URI)
    try:
        for _ in range(2):  # the second run changes nothing and still succeeds
            r = subprocess.run([*cmd, "--list"], capture_output=True, text=True, timeout=120, env=env)
            assert r.returncode == 0 and "done." in r.stdout, r.stdout + r.stderr
        db = client[name]
        assert set(VALIDATORS) <= set(db.list_collection_names())
        for coll, models in INDEXES.items():
            have = {ix["name"] for ix in db[coll].list_indexes()}
            assert {m.document["name"] for m in models} <= have, coll
        opts = db.command("listCollections", filter={"name": "users"})["cursor"]["firstBatch"][0]["options"]
        assert opts["validationLevel"] == "strict" and "$jsonSchema" in opts["validator"]
        assert "mongodb://" not in r.stdout or "@" not in r.stdout  # the URI is printed redacted
    finally:
        client.drop_database(name)
        client.close()
