from __future__ import annotations

import redis
from fastapi import APIRouter, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.deps import Db
from app.core.cache import get_redis
from memoryos_ml.models import get_models

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def live() -> dict:
    """The process is up."""
    return {"status": "ok"}


@router.get("/ready")
def ready(response: Response, db: Db) -> dict:
    """Dependencies are reachable. Models load on first use, so they do not affect readiness."""
    checks: dict[str, str] = {}
    try:
        db.execute(text("SELECT 1 FROM alembic_version"))
        checks["database"] = "ok"
    except SQLAlchemyError:
        checks["database"] = "unavailable"
    client = get_redis()
    if client is None:
        checks["redis"] = "not configured"
    else:
        try:
            client.ping()
            checks["redis"] = "ok"
        except redis.RedisError:
            checks["redis"] = "unavailable"
    ok = "unavailable" not in checks.values()
    response.status_code = 200 if ok else 503
    return {
        "status": "ok" if ok else "degraded",
        "checks": checks,
        "models_loaded": get_models().loaded(),
    }
