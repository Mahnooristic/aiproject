"""MongoDB access layer: connection, base models, repositories, indexes."""
from .base_model import MongoModel, OwnedModel, new_id, utcnow
from .connection import DatabaseUnavailable, MongoManager, get_db, mongo, redact_uri
from .indexes import C, ensure_schema
from .repository import DuplicateDocument, Repository
from .transactions import TransactionsUnsupported, run_in_transaction, supports_transactions

__all__ = ["MongoModel", "OwnedModel", "new_id", "utcnow", "DatabaseUnavailable", "MongoManager", "get_db", "mongo",
           "redact_uri", "C", "ensure_schema", "DuplicateDocument", "Repository", "TransactionsUnsupported",
           "run_in_transaction", "supports_transactions"]
