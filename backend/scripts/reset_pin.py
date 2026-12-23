"""Lets a student who forgot their PIN choose a new one. Check who is asking first (student card).

    python backend/scripts/reset_pin.py FA26-BCS-007

The student then signs in within 24 hours with the same name and roll number and enters the new PIN. This also
unlocks accounts that were made before PINs existed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.core.config import get_settings  # noqa: E402
from app.modules.auth.service import allow_pin_reset  # noqa: E402
from database import mongo  # noqa: E402


async def main(reg: str) -> int:
    s = get_settings()
    await mongo.connect(s.mongodb_uri, s.mongodb_db, timeout_ms=s.mongodb_timeout_ms)
    try:
        done = await allow_pin_reset(reg)
    finally:
        await mongo.close()
    print(f"{reg.upper()}: the next sign-in within 24 hours sets a new PIN." if done
          else f"{reg.upper()}: no quick-start account with this registration number.")
    return 0 if done else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    raise SystemExit(asyncio.run(main(sys.argv[1])))
