from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from app.auth.deps import CurrentUser, Db
from app.db.models import Contradiction, Document, Memory
from app.services import memories as service

router = APIRouter(prefix="/memories", tags=["memories"])
Kind = Literal["fact", "definition", "event", "preference", "note"]
Content = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


class EntityRef(BaseModel):
    id: uuid.UUID
    name: str


class EvidenceOut(BaseModel):
    excerpt: str
    score: float
    document_id: uuid.UUID | None
    document_title: str | None
    chunk_id: uuid.UUID | None
    from_conversation: bool
    current: bool


class MemoryOut(BaseModel):
    id: uuid.UUID
    content: str
    kind: str
    status: str
    status_reason: str | None
    origin: str
    importance: float
    confidence: float
    pinned: bool
    event_date: str | None
    access_count: int
    created_at: datetime
    updated_at: datetime
    entities: list[EntityRef]
    evidence: list[EvidenceOut]
    contradicted: bool


class MemoryPage(BaseModel):
    items: list[MemoryOut]
    total: int


class MemoryIn(BaseModel):
    content: Content
    kind: Kind = "note"
    pinned: bool = False


class MemoryPatch(BaseModel):
    content: Content | None = None
    kind: Kind | None = None
    pinned: bool | None = None
    status: Literal["active", "outdated"] | None = None


class BulkDelete(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


def present(db, memories: list[Memory]) -> list[MemoryOut]:
    document_ids = {e.document_id for m in memories for e in m.evidence if e.document_id}
    documents = {
        i: (title, current)
        for i, title, current in db.execute(
            select(Document.id, Document.title, Document.is_current).where(
                Document.id.in_(document_ids)
            )
        )
    }
    ids = [m.id for m in memories]
    disputed = {
        i
        for pair in db.execute(
            select(Contradiction.memory_a_id, Contradiction.memory_b_id).where(
                Contradiction.status == "open",
                Contradiction.memory_a_id.in_(ids) | Contradiction.memory_b_id.in_(ids),
            )
        )
        for i in pair
    }
    return [
        MemoryOut(
            **{
                f: getattr(m, f)
                for f in MemoryOut.model_fields
                if f not in {"entities", "evidence", "contradicted"}
            },
            entities=[EntityRef(id=e.id, name=e.name) for e in m.entities],
            evidence=[
                EvidenceOut(
                    excerpt=e.excerpt,
                    score=e.score,
                    document_id=e.document_id,
                    document_title=documents.get(e.document_id, (None, True))[0],
                    chunk_id=e.chunk_id,
                    from_conversation=e.message_id is not None,
                    current=documents.get(e.document_id, (None, True))[1],
                )
                for e in sorted(m.evidence, key=lambda e: -e.score)
            ],
            contradicted=m.id in disputed,
        )
        for m in memories
    ]


@router.get("")
def list_memories(
    user: CurrentUser,
    db: Db,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: Kind | None = None,
    status: Literal["active", "outdated", "all"] = "active",
    origin: Literal["document", "conversation", "manual"] | None = None,
    entity_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    min_confidence: Annotated[float, Query(ge=0, le=1)] = 0,
    sort: Literal[
        "importance", "newest", "confidence", "least_confident", "most_used"
    ] = "importance",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MemoryPage:
    items, total = service.listing(
        db, user.id, q, kind, None if status == "all" else status, origin, entity_id,
        document_id, min_confidence, sort, limit, offset,
    )  # fmt: skip
    return MemoryPage(items=present(db, items), total=total)


@router.post("", status_code=201)
def create_memory(body: MemoryIn, user: CurrentUser, db: Db) -> MemoryOut:
    return present(db, [service.create(db, user.id, body.content, body.kind, body.pinned)])[0]


@router.get("/timeline")
def timeline(
    user: CurrentUser,
    db: Db,
    bucket: Literal["day", "week", "month"] = "week",
    limit: Annotated[int, Query(ge=1, le=60)] = 26,
) -> list[dict]:
    return service.timeline(db, user.id, bucket, limit)


@router.post("/bulk-delete")
def bulk_delete(body: BulkDelete, user: CurrentUser, db: Db) -> dict[str, int]:
    return {"deleted": service.remove(db, user.id, body.ids)}


@router.get("/{memory_id}")
def get_memory(memory_id: uuid.UUID, user: CurrentUser, db: Db) -> MemoryOut:
    return present(db, [service.get(db, user.id, memory_id)])[0]


@router.patch("/{memory_id}")
def update_memory(memory_id: uuid.UUID, body: MemoryPatch, user: CurrentUser, db: Db) -> MemoryOut:
    memory = service.get(db, user.id, memory_id)
    return present(
        db, [service.edit(db, memory, body.content, body.kind, body.pinned, body.status)]
    )[0]


@router.delete("/{memory_id}", status_code=204)
def delete_memory(memory_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.get(db, user.id, memory_id)
    service.remove(db, user.id, [memory_id])
