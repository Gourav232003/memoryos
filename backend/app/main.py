"""Application factory."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import jobs
from app.api import (
    assistant,
    auth,
    dashboard,
    discoveries,
    documents,
    graph,
    health,
    memories,
    search,
)
from app.api import settings as settings_api
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger

log = get_logger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # With RQ the worker recovers interrupted jobs; otherwise this process owns them.
    if get_settings().job_backend == "thread":
        await run_in_threadpool(jobs.recover)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.is_production)
    app = FastAPI(
        title="MEMORY OS API",
        version="0.1.0",
        description="Personal knowledge and memory management.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        response = await call_next(request)
        if not request.url.path.startswith("/api/v1/health"):
            log.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                ms=round((time.perf_counter() - started) * 1000),
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/v1"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError):
        return JSONResponse({"detail": exc.message, **exc.extra}, status_code=exc.status)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        log.exception("unhandled_error", path=request.url.path, exc_info=exc)
        return JSONResponse({"detail": "Something went wrong on our side."}, status_code=500)

    for module in (
        auth,
        documents,
        memories,
        search,
        graph,
        assistant,
        discoveries,
        dashboard,
        settings_api,
        health,
    ):
        app.include_router(module.router, prefix="/api/v1")
    return app


app = create_app()
