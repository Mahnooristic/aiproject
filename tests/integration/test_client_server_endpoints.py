"""Phase 10 integration check: every endpoint the app's API client (sta_core ApiSession) calls exists on the
server with that HTTP method, and every endpoint the server offers to users is used by the app (or listed
here as deliberately not used by the app)."""
from __future__ import annotations

import re
from pathlib import Path

from app.main import create_app

from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parents[2]
CLIENT = ROOT / "mobile_app/packages/sta_core/lib/src/api_session.dart"

NOT_USED_BY_APP = {  # server endpoints with no button in the app, on purpose
    ("GET", "/health"), ("GET", "/health/ready"), ("GET", "/health/info"), ("POST", "/system/db-selftest"),
    ("GET", "/timetables/versions"),  # the per-file register (the app shows /timetables/history)
    ("GET", "/timetables"),  # all personal timetables incl. drafts (the app uses /active and /history)
    ("GET", "/timetables/aliases"), ("DELETE", "/timetables/aliases/{alias_id}"),  # API only (see README)
    ("GET", "/reminders"),  # reminder records (the phone uses /reminders/plan)
}


def client_calls() -> set[tuple[str, str]]:
    src = CLIENT.read_text()
    calls = set()
    for m in re.finditer(r"call(?:<[^>]*>)?\(\s*'(GET|POST|PUT|PATCH|DELETE)',\s*'([^']*)'", src):
        calls.add((m.group(1), m.group(2)))
    # the token refresh, the multipart upload and the keep / cancel decision are built separately
    calls |= {("POST", "/auth/refresh"), ("POST", "/uploads"), ("POST", "/timetables/$id/keep"),
              ("POST", "/timetables/$id/cancel"), ("GET", "/timetables/$id")}
    for needle in ("'/auth/refresh'", "'/uploads'", "'/keep'", "'/cancel'", "'/timetables/$id$suffix'"):
        assert needle in src, needle
    out = set()
    for method, path in calls:
        path = path.split("${")[0].split("?")[0]  # '/dashboard${day == null ...' -> '/dashboard'
        path = re.sub(r"\$q$", "", path)  # '/uploads/$id/preview$q' (query string) -> '/uploads/$id/preview'
        path = re.sub(r"\$\w+", "{}", path)  # '/uploads/$id' -> '/uploads/{}'
        out.add((method, path))
    return out


def server_routes() -> set[tuple[str, str]]:
    spec = create_app(make_settings()).openapi()
    return {(m.upper(), p) for p, ops in spec["paths"].items() for m in ops}


def norm(path: str) -> str:
    return re.sub(r"\{\w+\}", "{}", path)


def test_every_client_call_exists_on_the_server():
    server = {(m, norm(p)) for m, p in server_routes()}
    calls = client_calls()
    assert len(calls) >= 35
    missing = sorted(c for c in calls if c not in server)
    assert not missing, missing


def test_every_user_facing_endpoint_is_used_by_the_app():
    used = client_calls()
    unused = sorted((m, p) for m, p in server_routes() if (m, norm(p)) not in used and (m, p) not in NOT_USED_BY_APP)
    assert not unused, unused
