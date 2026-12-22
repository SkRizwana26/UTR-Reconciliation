"""FastAPI application entry point for the UTR Reconciliation system."""

from collections import defaultdict, deque
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
import time
from typing import AsyncIterator
from uuid import uuid4

# Ensure `backend/` is on sys.path when invoked from monorepo root or Vercel entrypoint
_BACKEND_DIR = str(Path(__file__).resolve().parents[1])
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, get_logger, request_id_ctx
from app.core.security import purge_expired_temp_files
from app.schemas.common import ApiResponse
from app.db.neon import dispose_engine
from app.services.mismatched_utr_store import ensure_schema
from app.services.session_store import session_store

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown hooks for safe ephemeral resource hygiene."""
    removed = purge_expired_temp_files(settings)
    session_store.purge_expired(settings)
    neon_ready = ensure_schema(settings)
    logger.info(
        "Starting %s v%s (env=%s, persistent_storage=%s, neon_mismatch_store=%s, purged_expired_temp=%d)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        settings.enable_persistent_storage,
        neon_ready,
        removed,
    )
    yield
    if os.getenv("VERCEL") != "1":
        session_store.clear_all()
        purge_expired_temp_files(settings)
    dispose_engine()
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Enterprise backend API for extracting Excel/CSV ledgers and digital/scanned "
            "Bank PDF statements, normalizing UTRs and Decimal amounts, detecting duplicates "
            "and partial payments, and returning auditable reconciliation results."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    rate_buckets: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid4().hex
        token = request_id_ctx.set(req_id)
        try:
            # Sliding-window per-IP rate limiting (disabled only for health probes)
            if settings.app_env != "test" and not request.url.path.endswith("/health"):
                client_ip = request.client.host if request.client else "unknown"
                now = time.monotonic()
                bucket = rate_buckets[client_ip]
                cutoff = now - 60.0
                while bucket and bucket[0] < cutoff:
                    bucket.popleft()
                if len(bucket) >= settings.rate_limit_requests_per_minute:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "success": False,
                            "data": None,
                            "message": "Rate limit exceeded. Please retry shortly.",
                            "error": {
                                "code": "RATE_LIMIT_EXCEEDED",
                                "message": "Too many requests from this client.",
                                "details": {"limit_per_minute": settings.rate_limit_requests_per_minute},
                            },
                        },
                        headers={"X-Request-ID": req_id, "Retry-After": "60"},
                    )
                bucket.append(now)

            response: Response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            return response
        finally:
            request_id_ctx.reset(token)

    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)

    @app.get("/", response_model=ApiResponse[dict], tags=["Root"], include_in_schema=False)
    async def root() -> ApiResponse[dict]:
        return ApiResponse(
            success=True,
            message=f"{settings.app_name} is running.",
            data={
                "version": settings.app_version,
                "docs": "/docs",
                "health": f"{settings.api_v1_prefix}/health",
            },
        )

    return app


app = create_app()
