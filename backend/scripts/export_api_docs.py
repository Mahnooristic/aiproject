"""Writes docs/openapi.json and docs/API.md from the running application's own OpenAPI schema.

    python backend/scripts/export_api_docs.py
Interactive docs: run the API in development and open http://localhost:8000/docs (Swagger UI) or /redoc."""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(48))  # only to build the schema; nothing is signed
os.environ.setdefault("APP_ENV", "development")

from app.core.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402

PUBLIC = {"/health", "/health/ready", "/health/info", "/auth/register/student", "/auth/register/faculty",
          "/auth/login", "/auth/quick-start", "/auth/refresh", "/auth/logout", "/auth/verify-email", "/auth/resend-verification",
          "/auth/forgot-password", "/auth/reset-password", "/system/db-selftest"}


def main() -> int:
    spec = create_app(get_settings()).openapi()
    (ROOT / "docs/openapi.json").write_text(json.dumps(spec, indent=2) + "\n")
    lines = ["# Smart Timetable AI - API reference", "",
             f"Generated from the application's OpenAPI schema ({spec['info']['title']} {spec['info']['version']}) by "
             "`backend/scripts/export_api_docs.py`; the machine-readable file is [`openapi.json`](openapi.json). "
             "Interactive docs: `/docs` (Swagger UI) and `/redoc` when `APP_ENV` is not production.", "",
             "**Conventions**", "",
             "* Every response is an envelope: `{\"success\": true, \"data\": ..., \"error\": null, \"meta\": "
             "{\"request_id\", \"timestamp\"}}`; errors have `success: false` and `error: {code, message, details}`.",
             "* Authentication: `Authorization: Bearer <access token>` (JWT, 15 minutes). `POST /auth/refresh` "
             "exchanges the refresh token for a new pair (rotation; reusing an old one revokes the session family).",
             "* \"Owner\" endpoints only ever see the signed-in user's data: another user's id answers 404.",
             "* Times: ISO 8601 UTC; class times (`HH:MM`) are local to the university's time zone (Asia/Karachi).", ""]
    tags: dict[str, list[tuple[str, str, dict]]] = {}
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            tags.setdefault((op.get("tags") or ["other"])[0], []).append((method.upper(), path, op))
    for tag in sorted(tags):
        lines += [f"## {tag}", "", "| Method | Path | Auth | Summary |", "|---|---|---|---|"]
        for method, path, op in sorted(tags[tag], key=lambda x: (x[1], x[0])):
            auth = ("refresh token (body)" if path in ("/auth/refresh", "/auth/logout") else
                    "public (off in production)" if path == "/system/db-selftest" else
                    "public" if path in PUBLIC else "Bearer token")
            summary = (op.get("summary") or "").strip()
            desc = (op.get("description") or "").strip().split("\n")[0]
            text = f"{summary}. {desc}" if desc and desc != summary else summary
            lines.append(f"| {method} | `{path}` | {auth} | {text.replace('|', '/')} |")
        lines.append("")
    (ROOT / "docs/API.md").write_text("\n".join(lines))
    print(f"{sum(len(v) for v in tags.values())} operations in {len(tags)} groups -> docs/API.md, docs/openapi.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
