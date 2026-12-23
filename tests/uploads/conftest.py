"""Upload tests reuse the Phase 02 fixtures: the full API on a fresh database of the REAL MongoDB."""
from ..auth import conftest as _auth

api = _auth.api
db = _auth.db


async def settle(api) -> None:
    """Waits until the in-process validations started by uploads have finished."""
    await api.app.state.validation.drain(timeout=600)  # a hang fails the test instead of blocking the suite
