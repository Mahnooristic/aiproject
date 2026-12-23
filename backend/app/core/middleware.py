"""Request context middleware: request id (X-Request-ID), timing header and one access-log line per request."""
from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .logging import request_id_var

log = logging.getLogger("app.access")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestContextMiddleware:
    """Pure ASGI middleware (does not break streaming / background tasks)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = {"code": 500, "started": False}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"], status["started"] = message["status"], True
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", rid.encode()))
                headers.append((b"x-response-time-ms", f"{(time.perf_counter() - start) * 1000:.1f}".encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            # Unhandled errors would otherwise reach Starlette's outer ServerErrorMiddleware, which runs
            # after this middleware and loses the request id. Answer with the 500 envelope here instead.
            if status["started"]:
                raise
            from .errors import error_response

            log.exception("unhandled error on %s %s", scope.get("method"), scope.get("path"))
            resp = error_response(500, "internal_error",
                                  "an unexpected error occurred; quote the request id when reporting it")
            await resp(scope, receive, send_wrapper)
        finally:
            ms = round((time.perf_counter() - start) * 1000, 1)
            path = scope.get("path", "")
            level = logging.WARNING if status["code"] >= 500 else logging.INFO
            if not path.startswith("/health") or status["code"] >= 400:
                log.log(level, "%s %s %s %.1fms", scope.get("method"), path, status["code"], ms,
                        extra={"method": scope.get("method"), "path": path, "status": status["code"], "duration_ms": ms})
            request_id_var.reset(token)
