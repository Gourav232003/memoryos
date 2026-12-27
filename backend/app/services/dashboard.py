"""Aggregates for the dashboard."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Activity,
    Contradiction,
    Document,
    Entity,
    Memory,
    Relation,
    RetrievalEvent,
    Topic,
)


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _cumulative(db: Session, model, user_id, start: datetime, days: list, *where) -> list[int]:
    day = func.date_trunc("day", model.created_at, "UTC")
    base = _count(db, model, model.user_id == user_id, model.created_at < start, *where)
    added = {
        d.date(): n
        for d, n in db.execute(
            select(day, func.count())
            .where(model.user_id == user_id, model.created_at >= start, *where)
            .group_by(day)
        )
    }
    out = []
    for d in days:
        base += added.get(d, 0)
        out.append(base)
    return out


def summary(db: Session, user_id: uuid.UUID, window_days: int) -> dict:
    now = datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=window_days - 1)
    week = now - timedelta(days=7)
    days = [(start + timedelta(days=i)).date() for i in range(window_days)]
    live = (Document.is_current, Document.status == "ready")
    active = (Memory.status == "active",)

    events = db.execute(
        select(
            func.count(),
            func.count().filter(RetrievalEvent.answered),
            func.percentile_cont(0.5).within_group(RetrievalEvent.latency_ms),
            func.percentile_cont(0.95).within_group(RetrievalEvent.latency_ms),
            func.avg(RetrievalEvent.top_score),
        ).where(RetrievalEvent.user_id == user_id, RetrievalEvent.created_at >= start)
    ).one()
    day = func.date_trunc("day", RetrievalEvent.created_at, "UTC")
    per_day = {
        d.date(): (n, ok)
        for d, n, ok in db.execute(
            select(day, func.count(), func.count().filter(RetrievalEvent.answered))
            .where(RetrievalEvent.user_id == user_id, RetrievalEvent.created_at >= start)
            .group_by(day)
        )
    }
    growth = {
        "documents": _cumulative(db, Document, user_id, start, days, *live),
        "memories": _cumulative(db, Memory, user_id, start, days, *active),
        "concepts": _cumulative(db, Entity, user_id, start, days),
    }
    return {
        "totals": {
            "documents": _count(db, Document, Document.user_id == user_id, *live),
            "documents_this_week": _count(
                db, Document, Document.user_id == user_id, *live, Document.created_at >= week
            ),
            "memories": _count(db, Memory, Memory.user_id == user_id, *active),
            "memories_this_week": _count(
                db, Memory, Memory.user_id == user_id, *active, Memory.created_at >= week
            ),
            "entities": _count(db, Entity, Entity.user_id == user_id),
            "relations": _count(db, Relation, Relation.user_id == user_id),
            "words": db.scalar(
                select(func.coalesce(func.sum(Document.word_count), 0)).where(
                    Document.user_id == user_id, *live
                )
            ),
            "open_contradictions": _count(
                db, Contradiction, Contradiction.user_id == user_id, Contradiction.status == "open"
            ),
            "processing": _count(
                db,
                Document,
                Document.user_id == user_id,
                Document.status.in_(("queued", "processing")),
            ),
        },
        "entity_types": dict(
            db.execute(
                select(Entity.type, func.count())
                .where(Entity.user_id == user_id)
                .group_by(Entity.type)
                .order_by(func.count().desc())
            ).all()
        ),
        "average_confidence": db.scalar(
            select(func.avg(Memory.confidence)).where(Memory.user_id == user_id, *active)
        ),
        "topics": [
            {
                "id": t.id,
                "label": t.label,
                "keywords": t.keywords,
                "passages": t.chunk_count,
                "documents": t.document_count,
            }
            for t in db.scalars(
                select(Topic)
                .where(Topic.user_id == user_id)
                .order_by(Topic.chunk_count.desc(), Topic.label)
                .limit(8)
            )
        ],
        "growth": [
            {
                "date": d,
                "documents": growth["documents"][i],
                "memories": growth["memories"][i],
                "concepts": growth["concepts"][i],
            }
            for i, d in enumerate(days)
        ],
        "retrieval": {
            "questions": events[0],
            "answered": events[1],
            "median_ms": events[2],
            "p95_ms": events[3],
            "average_relevance": events[4],
            "daily": [
                {
                    "date": d,
                    "answered": per_day.get(d, (0, 0))[1],
                    "unanswered": per_day.get(d, (0, 0))[0] - per_day.get(d, (0, 0))[1],
                }
                for d in days
            ],
        },
        "activity": [
            {"id": a.id, "kind": a.kind, "title": a.title, "ref_id": a.ref_id, "at": a.created_at}
            for a in db.scalars(
                select(Activity)
                .where(Activity.user_id == user_id)
                .order_by(Activity.created_at.desc())
                .limit(10)
            )
        ],
    }
