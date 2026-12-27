"""Background jobs with interchangeable backends."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy import exists, select, update

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import Document, User
from app.db.session import session_scope

log = get_logger(__name__)
QUEUE = "memoryos"


def run_document(document_id: str) -> None:
    from app.ingestion.pipeline import process_document

    process_document(uuid.UUID(document_id))
    with session_scope() as db:
        user_id = db.scalar(select(Document.user_id).where(Document.id == uuid.UUID(document_id)))
        if user_id is None:
            return
        # With a batch of uploads, refresh once, after the last one.
        waiting = db.scalar(
            select(
                exists().where(
                    Document.user_id == user_id, Document.status.in_(("queued", "processing"))
                )
            )
        )
    if not waiting:
        run_insights(str(user_id))


def run_insights(user_id: str) -> None:
    from app.discovery.engine import refresh

    with session_scope() as db:
        refresh(db, uuid.UUID(user_id))


@lru_cache
def _pool() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="jobs")


def _guarded(fn, arg: str) -> None:
    try:
        fn(arg)
    except Exception:
        log.exception("job_failed", job=fn.__name__, arg=arg)


@lru_cache
def _queue():
    import redis
    from rq import Queue

    return Queue(QUEUE, connection=redis.Redis.from_url(get_settings().redis_url))


def _enqueue(fn, arg: str) -> None:
    backend = get_settings().job_backend
    if backend == "inline":
        fn(arg)
    elif backend == "thread":
        _pool().submit(_guarded, fn, arg)
    else:
        _queue().enqueue(fn, arg, job_timeout=3600, result_ttl=0, failure_ttl=86400)


def enqueue_document(document_id: uuid.UUID) -> None:
    _enqueue(run_document, str(document_id))


def enqueue_insights(user_id: uuid.UUID) -> None:
    _enqueue(run_insights, str(user_id))


def recover() -> int:
    """Requeue work that a restart interrupted. Call once, before accepting new jobs."""
    with session_scope() as db:
        documents = db.scalars(
            update(Document)
            .where(Document.status.in_(("queued", "processing")))
            .values(status="queued")
            .returning(Document.id)
        ).all()
        users = db.scalars(select(User.id).where(User.insights_stale)).all()
    for document_id in documents:
        enqueue_document(document_id)
    if not documents:
        for user_id in users:
            enqueue_insights(user_id)
    return len(documents)
