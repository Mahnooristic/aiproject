"""Write a random JWT_SECRET into the project .env (created from .env.example if missing).

    python backend/scripts/generate_secret.py [--force] [--print]
"""
from __future__ import annotations

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    from app.core.config import validate_jwt_secret

    secret = secrets.token_urlsafe(48)
    if "--print" in sys.argv:
        print(secret)
        return 0
    env = ROOT / ".env"
    if not env.exists():
        env.write_text((ROOT / ".env.example").read_text())
    out, done = [], False
    for line in env.read_text().splitlines():
        if line.startswith("JWT_SECRET="):
            cur = line.split("=", 1)[1].strip()
            if cur and "--force" not in sys.argv:
                try:
                    validate_jwt_secret(cur)
                    print(".env already has a valid JWT_SECRET (use --force to replace it).")
                    return 0
                except ValueError:
                    pass
            line, done = f"JWT_SECRET={secret}", True
        out.append(line)
    if not done:
        out.append(f"JWT_SECRET={secret}")
    env.write_text("\n".join(out) + "\n")
    print(f"wrote a random JWT_SECRET to {env}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
