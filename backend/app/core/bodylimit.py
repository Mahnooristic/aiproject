"""Request body size limits, enforced while the body streams in.

* A declared `Content-Length` above the limit is refused before anything is read.
* Without `Content-Length` (chunked transfer), bytes are counted as they arrive and the request is
  stopped as soon as the limit is passed, so an oversized upload never fills the disk or memory.

Upload routes get `MAX_UPLOAD_MB` plus room for the multipart envelope; every other route 1 MiB
(they only take small JSON bodies).
"""
from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import AppError, error_response

MULTIPART_OVERHEAD = 256 * 1024


class PayloadTooLarge(AppError):
    status_code, code = 413, "payload_too_large"


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, default_limit: int, upload_limit: int, upload_prefix: str = "/uploads") -> None:
        self.app, self.default_limit, self.upload_limit, self.upload_prefix = app, default_limit, upload_limit, upload_prefix

    def _limit_for(self, path: str) -> tuple[int, str, str]:
        if path == self.upload_prefix or path.startswith(self.upload_prefix + "/"):
            mb = (self.upload_limit - MULTIPART_OVERHEAD) / 2**20
            return self.upload_limit, "file_too_large", f"The file is larger than the {mb:g} MB limit."
        return self.default_limit, "payload_too_large", "The request body is too large."

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        limit, code, message = self._limit_for(scope.get("path", ""))
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                too_big = False
            if too_big:
                await error_response(413, code, message)(scope, receive, send)
                return

        state = {"received": 0, "exceeded": False, "started": False, "replaced": False}

        async def limited_receive() -> Message:
            message_ = await receive()
            if message_["type"] == "http.request":
                state["received"] += len(message_.get("body", b""))
                if state["received"] > limit:
                    state["exceeded"] = True
                    raise PayloadTooLarge(message, code=code)
            return message_

        async def send_413() -> None:
            state["started"] = state["replaced"] = True
            await error_response(413, code, message)(scope, receive, send)

        async def guarded_send(message_: Message) -> None:
            # Once the body was cut off, whatever the handler answers (its own 413, or e.g. FastAPI's
            # generic 400 "error parsing the body") is replaced by one 413 with the real reason, and every
            # later message of the original response is dropped.
            if state["replaced"]:
                return
            if state["exceeded"] and not state["started"]:
                if message_["type"] == "http.response.start":
                    await send_413()
                return
            if message_["type"] == "http.response.start":
                state["started"] = True
            await send(message_)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except PayloadTooLarge:
            if state["started"]:
                if state["replaced"]:
                    return
                raise
            await send_413()
