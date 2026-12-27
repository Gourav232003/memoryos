"""Search across documents and memories, with analytics."""

from __future__ import annotations

import time
import uuid
from dataclasses import replace

from sqlalchemy.orm import Session

from app.db.models import RetrievalEvent
from app.discovery.engine import WEAK_RELEVANCE
from app.retrieval import engine
from app.retrieval.engine import Filters, Hit, Mode
from app.retrieval.understanding import parse


def log_event(
    db: Session, user_id: uuid.UUID, source: str, query: str, embedding, hits: list[Hit],
    answered: bool, started: float, timings: dict,
) -> None:  # fmt: skip
    db.add(
        RetrievalEvent(
            user_id=user_id,
            source=source,
            query=query[:2000],
            result_count=len(hits),
            top_score=max((h.score for h in hits), default=None),
            answered=answered,
            latency_ms=round((time.perf_counter() - started) * 1000),
            timings=timings,
            embedding=embedding,
        )
    )


def search(
    db: Session, user_id: uuid.UUID, query: str, filters: Filters, k: int, mode: Mode, rerank: bool
) -> dict:
    started = time.perf_counter()
    parsed = parse(query)
    if filters.since is None and filters.until is None and (parsed.since or parsed.until):
        filters = replace(filters, since=parsed.since, until=parsed.until)
    result = engine.search_chunks(db, user_id, parsed.search_text, filters, k, mode, rerank)
    memories = engine.search_memories(
        db, user_id, parsed.search_text, 5, filters.since, filters.until, rerank
    )
    if rerank:
        memories = [m for m in memories if m.score >= 0.05]
    best = max((h.score for h in result.hits), default=0.0)
    log_event(
        db, user_id, "search", query, result.embedding, result.hits,
        best >= WEAK_RELEVANCE, started, result.timings,
    )  # fmt: skip
    db.commit()
    return {
        "query": parsed,
        "hits": result.hits,
        "memories": memories,
        "timings": result.timings,
        "since": filters.since,
        "until": filters.until,
    }
