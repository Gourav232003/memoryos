"""Memory management on behalf of the user."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.errors import Conflict, NotFound
from app.db.models import (
    Activity,
    Contradiction,
    Document,
    Entity,
    Memory,
    MemoryEvidence,
    memory_entities,
)
from app.ingestion.pipeline import lock_user
from app.memory import engine
from memoryos_ml.entities import normalise
from memoryos_ml.models import get_models


def get(db: Session, user_id: uuid.UUID, memory_id: uuid.UUID) -> Memory:
    memory = engine.load(db, user_id, memory_id)
    if memory is None:
        raise NotFound("Memory not found")
    return memory


def listing(
    db: Session,
    user_id: uuid.UUID,
    q: str | None = None,
    kind: str | None = None,
    status: str | None = "active",
    origin: str | None = None,
    entity_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    min_confidence: float = 0.0,
    sort: str = "importance",
    limit: int = 30,
    offset: int = 0,
) -> tuple[list[Memory], int]:
    where = [Memory.user_id == user_id, Memory.confidence >= min_confidence]
    if q:
        where.append(Memory.tsv.op("@@")(func.websearch_to_tsquery("english", q)))
    if kind:
        where.append(Memory.kind == kind)
    if status:
        where.append(Memory.status == status)
    if origin:
        where.append(Memory.origin == origin)
    if entity_id:
        where.append(
            Memory.id.in_(
                select(memory_entities.c.memory_id).where(memory_entities.c.entity_id == entity_id)
            )
        )
    if document_id:
        where.append(
            Memory.id.in_(
                select(MemoryEvidence.memory_id).where(MemoryEvidence.document_id == document_id)
            )
        )
    order = {
        "importance": Memory.importance.desc(),
        "newest": Memory.created_at.desc(),
        "confidence": Memory.confidence.desc(),
        "least_confident": Memory.confidence.asc(),
        "most_used": Memory.access_count.desc(),
    }[sort]
    total = db.scalar(select(func.count()).select_from(Memory).where(*where)) or 0
    rows = db.scalars(
        select(Memory)
        .options(selectinload(Memory.entities), selectinload(Memory.evidence))
        .where(*where)
        .order_by(Memory.pinned.desc(), order, Memory.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return list(rows), total


def link_entities(db: Session, user_id: uuid.UUID, text: str) -> list[uuid.UUID]:
    """Known graph entities that a text mentions."""
    padded = f" {normalise(text)} "
    return [
        i
        for i, norm in db.execute(select(Entity.id, Entity.norm).where(Entity.user_id == user_id))
        if f" {norm} " in padded or f" {norm}s " in padded
    ]


def create(db: Session, user_id: uuid.UUID, content: str, kind: str, pinned: bool) -> Memory:
    lock_user(db, user_id)
    duplicate = db.scalar(
        select(Memory).where(
            Memory.user_id == user_id, func.lower(Memory.content) == content.lower()
        )
    )
    if duplicate:
        raise Conflict("You already have this memory", memory_id=str(duplicate.id))
    memory = Memory(
        id=uuid.uuid4(),
        user_id=user_id,
        content=content,
        kind=kind,
        origin="manual",
        salience=0.7,
        pinned=pinned,
        status="active",
        access_count=0,
        embedding=get_models().embed([content])[0],
    )
    db.add(memory)
    db.flush()
    _relink(db, memory)
    engine.recheck(db, memory)
    db.add(Activity(user_id=user_id, kind="memory_added", title=content[:300], ref_id=memory.id))
    db.commit()
    return get(db, user_id, memory.id)


def edit(
    db: Session,
    memory: Memory,
    content: str | None,
    kind: str | None,
    pinned: bool | None,
    status: str | None,
) -> Memory:
    lock_user(db, memory.user_id)
    if kind is not None:
        memory.kind = kind
    if pinned is not None:
        memory.pinned = pinned
    if status is not None and status != memory.status:
        memory.status = status
        memory.status_reason = "Marked outdated by you" if status == "outdated" else None
        if status == "outdated":
            _close_contradictions(db, memory.id)
    if content is not None and content != memory.content:
        # The user's wording is now the authority; excerpts that backed the old text no longer do.
        memory.content = content
        memory.origin = "manual"
        memory.embedding = get_models().embed([content])[0]
        db.execute(delete(MemoryEvidence).where(MemoryEvidence.memory_id == memory.id))
        db.flush()
        _relink(db, memory)
        engine.recheck(db, memory)
    db.flush()
    engine.rescore(db, memory.user_id, [memory.id])
    db.commit()
    db.expire_all()
    return get(db, memory.user_id, memory.id)


def _relink(db: Session, memory: Memory) -> None:
    db.execute(memory_entities.delete().where(memory_entities.c.memory_id == memory.id))
    ids = link_entities(db, memory.user_id, memory.content)
    if ids:
        db.execute(
            memory_entities.insert(), [{"memory_id": memory.id, "entity_id": i} for i in ids]
        )


def _close_contradictions(db: Session, memory_id: uuid.UUID) -> None:
    touching = or_(Contradiction.memory_a_id == memory_id, Contradiction.memory_b_id == memory_id)
    db.execute(
        update(Contradiction)
        .where(touching, Contradiction.status == "open")
        .values(status="resolved", resolution="outdated", resolved_at=datetime.now(UTC))
    )


def remove(db: Session, user_id: uuid.UUID, ids: list[uuid.UUID]) -> int:
    lock_user(db, user_id)
    rivals = {
        m
        for a, b in db.execute(
            select(Contradiction.memory_a_id, Contradiction.memory_b_id).where(
                Contradiction.user_id == user_id,
                or_(Contradiction.memory_a_id.in_(ids), Contradiction.memory_b_id.in_(ids)),
            )
        )
        for m in (a, b)
    } - set(ids)
    count = db.execute(delete(Memory).where(Memory.user_id == user_id, Memory.id.in_(ids))).rowcount
    engine.rescore(db, user_id, list(rivals))
    db.commit()
    return count


def timeline(db: Session, user_id: uuid.UUID, bucket: str, limit: int) -> list[dict]:
    """How knowledge developed: per period, what was added and which concepts were new."""
    period = func.date_trunc(bucket, Memory.created_at)
    rows = db.execute(
        select(period.label("p"), Memory.kind, func.count())
        .where(Memory.user_id == user_id)
        .group_by("p", Memory.kind)
    ).all()
    out: dict[datetime, dict] = {}

    def slot(p: datetime) -> dict:
        return out.setdefault(
            p,
            {
                "period": p,
                "memories": 0,
                "kinds": {},
                "documents": [],
                "concepts": [],
                "highlights": [],
            },
        )

    for p, kind, n in rows:
        s = slot(p)
        s["memories"] += n
        s["kinds"][kind] = n
    for p, i, title, version in db.execute(
        select(
            func.date_trunc(bucket, Document.created_at),
            Document.id,
            Document.title,
            Document.version,
        )
        .where(Document.user_id == user_id, Document.status == "ready")
        .order_by(Document.created_at)
    ):
        slot(p)["documents"].append({"id": i, "title": title, "version": version})
    periods = sorted(out, reverse=True)[:limit]
    for p in periods:
        s = out[p]
        s["concepts"] = [
            {"id": i, "name": n}
            for i, n in db.execute(
                select(Entity.id, Entity.name)
                .where(Entity.user_id == user_id, func.date_trunc(bucket, Entity.created_at) == p)
                .order_by(Entity.score.desc(), Entity.name)
                .limit(8)
            )
        ]
        s["highlights"] = [
            {"id": m.id, "content": m.content, "kind": m.kind, "confidence": m.confidence}
            for m in db.scalars(
                select(Memory)
                .where(Memory.user_id == user_id, period == p, Memory.status == "active")
                .order_by(Memory.importance.desc())
                .limit(4)
            )
        ]
    return [out[p] for p in periods]


def contradictions(db: Session, user_id: uuid.UUID, status: str) -> list[Contradiction]:
    return list(
        db.scalars(
            select(Contradiction)
            .options(
                selectinload(Contradiction.memory_a).selectinload(Memory.evidence),
                selectinload(Contradiction.memory_b).selectinload(Memory.evidence),
            )
            .where(Contradiction.user_id == user_id, Contradiction.status == status)
            .order_by(Contradiction.score.desc(), Contradiction.created_at.desc())
        )
    )


def resolve(db: Session, user_id: uuid.UUID, contradiction_id: uuid.UUID, action: str) -> None:
    """keep_a / keep_b mark the other side outdated; keep_both and dismiss close the case."""
    item = db.scalar(
        select(Contradiction).where(
            Contradiction.id == contradiction_id, Contradiction.user_id == user_id
        )
    )
    if item is None:
        raise NotFound("Contradiction not found")
    if item.status != "open":
        raise Conflict("This contradiction has already been resolved")
    item.status = "dismissed" if action == "dismiss" else "resolved"
    item.resolution = action
    item.resolved_at = datetime.now(UTC)
    a, b = item.memory_a_id, item.memory_b_id
    if action in {"keep_a", "keep_b"}:
        loser = db.get_one(Memory, b if action == "keep_a" else a)
        loser.status = "outdated"
        loser.status_reason = "Replaced when you resolved a contradiction"
        db.flush()
        _close_contradictions(db, loser.id)
    db.add(
        Activity(
            user_id=user_id, kind="contradiction_resolved", title=item.explanation[:300], ref_id=a
        )
    )
    db.flush()
    engine.rescore(db, user_id, [a, b])
    db.commit()
