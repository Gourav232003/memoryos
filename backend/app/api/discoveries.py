from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app import jobs
from app.auth.deps import CurrentUser, Db
from app.core.errors import NotFound
from app.db.models import Document, DocumentLink, Topic
from app.discovery import engine
from app.services import memories as memory_service

from .memories import MemoryOut, present

router = APIRouter(prefix="/discoveries", tags=["discoveries"])


class ContradictionOut(BaseModel):
    id: uuid.UUID
    score: float
    explanation: str
    status: str
    resolution: str | None
    created_at: datetime
    memory_a: MemoryOut
    memory_b: MemoryOut


class ResolveIn(BaseModel):
    action: Literal["keep_a", "keep_b", "keep_both", "dismiss"]


@router.get("/connections")
def connections(
    user: CurrentUser, db: Db, sort: Literal["strongest", "surprising"] = "surprising"
) -> list[dict]:
    a, b = aliased(Document), aliased(Document)
    order = DocumentLink.surprise if sort == "surprising" else DocumentLink.score
    rows = db.execute(
        select(DocumentLink, a.title, b.title)
        .join(a, a.id == DocumentLink.document_a_id)
        .join(b, b.id == DocumentLink.document_b_id)
        .where(DocumentLink.user_id == user.id)
        .order_by(order.desc())
        .limit(40)
    ).all()
    return [
        {
            "id": link.id,
            "score": link.score,
            "similarity": link.similarity,
            "surprise": link.surprise,
            "shared": link.shared,
            "a": {"id": link.document_a_id, "title": ta, "excerpt": link.excerpt_a},
            "b": {"id": link.document_b_id, "title": tb, "excerpt": link.excerpt_b},
        }
        for link, ta, tb in rows
    ]


@router.get("/topics")
def topics(user: CurrentUser, db: Db) -> list[dict]:
    rows = db.scalars(
        select(Topic)
        .where(Topic.user_id == user.id)
        .order_by(Topic.document_count.desc(), Topic.chunk_count.desc())
    )
    return [
        {
            "id": t.id,
            "label": t.label,
            "keywords": t.keywords,
            "passages": t.chunk_count,
            "documents": t.document_count,
            "cohesion": t.cohesion,
        }
        for t in rows
    ]


@router.get("/gaps")
def gaps(user: CurrentUser, db: Db) -> dict:
    return {
        "concepts": engine.gaps(db, user.id),
        "questions": engine.unanswered_questions(db, user.id),
    }


@router.get("/recommendations")
def recommendations(user: CurrentUser, db: Db) -> list[dict]:
    return engine.recommendations(db, user.id)


@router.get("/learning-path")
def learning_path(target: uuid.UUID, user: CurrentUser, db: Db) -> list[dict]:
    steps = engine.learning_path(db, user.id, target)
    if steps is None:
        raise NotFound("Not found in your knowledge graph")
    return steps


@router.get("/contradictions")
def contradictions(
    user: CurrentUser, db: Db, status: Literal["open", "resolved", "dismissed"] = "open"
) -> list[ContradictionOut]:
    items = memory_service.contradictions(db, user.id, status)
    shown = {m.id: m for m in present(db, [x for c in items for x in (c.memory_a, c.memory_b)])}
    return [
        ContradictionOut(
            id=c.id,
            score=c.score,
            explanation=c.explanation,
            status=c.status,
            resolution=c.resolution,
            created_at=c.created_at,
            memory_a=shown[c.memory_a_id],
            memory_b=shown[c.memory_b_id],
        )
        for c in items
    ]


@router.post("/contradictions/{contradiction_id}/resolve", status_code=204)
def resolve(contradiction_id: uuid.UUID, body: ResolveIn, user: CurrentUser, db: Db) -> None:
    memory_service.resolve(db, user.id, contradiction_id, body.action)


@router.post("/refresh", status_code=202)
def refresh(user: CurrentUser) -> dict[str, str]:
    jobs.enqueue_insights(user.id)
    return {"status": "queued"}
