"""FastAPI application factory.

    uvicorn app.main:app --reload            (run from backend/, with the repo root on PYTHONPATH)
"""
from __future__ import annotations

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Make the top-level `ai_engine` and `database` packages importable when running from backend/.
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from database import DatabaseUnavailable, ensure_schema, mongo  # noqa: E402

from .core.bodylimit import MULTIPART_OVERHEAD, BodyLimitMiddleware  # noqa: E402
from .core.config import Settings, get_settings  # noqa: E402
from .core.errors import install_error_handlers  # noqa: E402
from .core.logging import configure_logging  # noqa: E402
from .core.middleware import RequestContextMiddleware  # noqa: E402
from .modules.auth.router import router as auth_router  # noqa: E402
from .modules.uploads.processing import ValidationDispatcher  # noqa: E402
from .modules.assistant.router import router as assistant_router  # noqa: E402
from .modules.reminders.router import router as reminders_router  # noqa: E402
from .modules.timetables.router import me_router as dashboard_router  # noqa: E402
from .modules.timetables.router import router as timetables_router  # noqa: E402
from .modules.uploads.router import router as uploads_router  # noqa: E402
from .modules.users.router import router as users_router  # noqa: E402
from .routers import health  # noqa: E402

log = logging.getLogger("app")


def create_app(settings: Settings | None = None, *, connect_db: bool = True) -> FastAPI:
    s = settings or get_settings()
    configure_logging(s.log_level, s.json_logs)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        s.check()  # raises ValueError with every configuration problem listed
        if connect_db:
            try:
                db = await mongo.connect(s.mongodb_uri, s.mongodb_db, timeout_ms=s.mongodb_timeout_ms)
                await ensure_schema(db)
            except DatabaseUnavailable:
                if s.mongodb_required:
                    raise
                log.error("starting WITHOUT MongoDB (MONGODB_REQUIRED=false); /health/ready reports not_ready")
        log.info("%s %s started (env=%s)", s.app_name, s.app_version, s.app_env)
        try:
            yield
        finally:
            try:  # let running in-process validations finish (an interrupted one is re-claimable later)
                await asyncio.wait_for(app.state.validation.drain(), timeout=30)
            except asyncio.TimeoutError:
                log.warning("shutdown: validations still running were left for a retry")
            await mongo.close()

    app = FastAPI(
        title=f"{s.app_name} API", version=s.app_version, lifespan=lifespan,
        docs_url="/docs" if s.docs_enabled else None, redoc_url="/redoc" if s.docs_enabled else None,
        openapi_url="/openapi.json" if s.docs_enabled else None,
    )
    app.state.settings = s
    app.state.validation = ValidationDispatcher(s)
    origins = s.cors_origins or (["*"] if s.app_env == "development" else [])
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"],
                           expose_headers=["X-Request-ID"])
    app.add_middleware(BodyLimitMiddleware, default_limit=1024 * 1024,
                       upload_limit=s.max_upload_mb * 1024 * 1024 + MULTIPART_OVERHEAD,
                       upload_prefix=f"{s.api_prefix}/uploads")
    app.add_middleware(RequestContextMiddleware)  # outermost: request id + access log cover the 413 too
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(health.diagnostics, prefix=s.api_prefix)
    app.include_router(auth_router, prefix=s.api_prefix)
    app.include_router(users_router, prefix=s.api_prefix)
    app.include_router(uploads_router, prefix=s.api_prefix)
    app.include_router(timetables_router, prefix=s.api_prefix)
    app.include_router(dashboard_router, prefix=s.api_prefix)
    app.include_router(assistant_router, prefix=s.api_prefix)
    app.include_router(reminders_router, prefix=s.api_prefix)
    return app


app = create_app()
