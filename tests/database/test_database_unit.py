"""Database utilities that need no server."""
from datetime import timezone

import pytest

from database import DatabaseUnavailable, MongoManager, MongoModel, OwnedModel, Repository, redact_uri
from database.connection import client_options


def test_redact_uri():
    assert redact_uri("mongodb+srv://sta:S3cr3t%40x@cluster0.ab.mongodb.net/?w=majority") == \
        "mongodb+srv://sta:***@cluster0.ab.mongodb.net/?w=majority"
    assert redact_uri("mongodb://localhost:27017") == "mongodb://localhost:27017"


def test_atlas_srv_uses_tls():
    assert client_options("mongodb+srv://u:p@c.mongodb.net")["tls"] is True
    assert "tls" not in client_options("mongodb://localhost:27017")
    o = client_options("mongodb://x", timeout_ms=1234)
    assert o["serverSelectionTimeoutMS"] == 1234 and o["retryWrites"] and o["tz_aware"]


class Note(OwnedModel):
    text: str


def test_model_round_trip():
    n = Note(user_id="u1", text="hi")
    doc = n.to_mongo()
    assert doc["_id"] == n.id and "id" not in doc and doc["created_at"].tzinfo == timezone.utc
    assert Note.from_mongo(doc) == n and Note.from_mongo(None) is None
    with pytest.raises(Exception):
        Note(user_id="", text="x")


def test_scope_cannot_be_overridden():
    q = Repository._q({"_id": "a", "user_id": "attacker"}, {"user_id": "owner"})
    assert q == {"_id": {"$exists": False}}  # matches nothing
    assert Repository._q({"_id": "a"}, {"user_id": "owner"}) == {"_id": "a", "user_id": "owner"}


async def test_connect_errors_are_actionable():
    m = MongoManager()
    with pytest.raises(DatabaseUnavailable, match="MONGODB_URI is not set"):
        await m.connect("", "db")
    with pytest.raises(DatabaseUnavailable, match="invalid MONGODB_URI"):
        await m.connect("not-a-uri", "db")
    with pytest.raises(DatabaseUnavailable, match="cannot reach MongoDB"):
        await m.connect("mongodb://127.0.0.1:1", "db", timeout_ms=400)
    assert not m.connected and (await m.ping()) == (False, None)


def test_get_db_before_connect():
    with pytest.raises(DatabaseUnavailable):
        MongoManager().get_db()
    assert issubclass(Note, MongoModel)


async def test_transactions_require_a_connection():
    from database import run_in_transaction, supports_transactions
    from database.connection import mongo as m
    assert m.client is None
    with pytest.raises(DatabaseUnavailable):
        await supports_transactions()
    with pytest.raises(DatabaseUnavailable):
        await run_in_transaction(lambda s: None)
