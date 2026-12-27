from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.auth.deps import CurrentUser, Db
from app.retrieval.engine import Filters, Hit
from app.services import search as service

from .documents import FileType

router = APIRouter(prefix="/search", tags=["search"])


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    rerank: bool = True
    k: int = Field(10, ge=1, le=50)
    document_ids: list[uuid.UUID] | None = Field(None, max_length=200)
    file_types: list[FileType] | None = None
    tags: list[str] | None = Field(None, max_length=20)
    topic_id: uuid.UUID | None = None
    since: datetime | None = None
    until: datetime | None = None


class HitOut(BaseModel):
    kind: str
    id: uuid.UUID
    text: str
    score: float
    title: str
    document_id: uuid.UUID | None
    heading: str | None
    page: int | None
    created_at: datetime | None
    confidence: float | None
    vector_rank: int | None
    keyword_rank: int | None
    flagged: bool

    @classmethod
    def of(cls, h: Hit) -> HitOut:
        return cls(**{f: getattr(h, f) for f in cls.model_fields})


class SearchOut(BaseModel):
    interpreted_as: str
    since: datetime | None
    until: datetime | None
    hits: list[HitOut]
    memories: list[HitOut]
    timings: dict[str, float]


@router.post("")
def search(body: SearchIn, user: CurrentUser, db: Db) -> SearchOut:
    filters = Filters(
        body.document_ids, body.file_types, body.tags, body.topic_id, body.since, body.until
    )
    out = service.search(db, user.id, body.query, filters, body.k, body.mode, body.rerank)
    return SearchOut(
        interpreted_as=out["query"].search_text,
        since=out["since"],
        until=out["until"],
        hits=[HitOut.of(h) for h in out["hits"]],
        memories=[HitOut.of(h) for h in out["memories"]],
        timings=out["timings"],
    )
