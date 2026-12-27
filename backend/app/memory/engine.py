"""Memory consolidation, evidence, confidence and lifecycle."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Contradiction,
    Document,
    Entity,
    EntityMention,
    Memory,
    MemoryEvidence,
    memory_entities,
)
from memoryos_ml import scoring
from memoryos_ml.contradiction import (
    MIN_SIMILARITY,
    THRESHOLD,
    comparable,
    contradiction_scores,
    explain,
)
from memoryos_ml.models import get_models

STATED = 0.62  # one document stating something outright
SAID_IN_CHAT = 0.55
NEIGHBOURS = 5
MERGE_SIMILARITY = 0.80
SUPPORT_SIMILARITY = 0.70


@dataclass
class NewMemory:
    text: str
    kind: str
    salience: float
    embedding: np.ndarray
    origin: str
    entity_ids: list[uuid.UUID]
    document_id: uuid.UUID | None = None
    chunk_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    excerpt: str | None = None
    event_date: str | None = None


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _key(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", text))


def add_evidence(db: Session, memory: Memory, item: NewMemory, score: float) -> None:
    excerpt = item.excerpt or item.text
    db.add(
        MemoryEvidence(
            user_id=memory.user_id,
            memory_id=memory.id,
            document_id=item.document_id,
            chunk_id=item.chunk_id,
            message_id=item.message_id,
            excerpt=excerpt,
            excerpt_hash=_hash(excerpt),
            score=score,
        )
    )


def consolidate(db: Session, user_id: uuid.UUID, items: list[NewMemory]) -> list[Memory]:
    """Merge new statements into the store.

    Each statement is compared with its nearest neighbours. Mutual entailment with matching
    figures merges it; one-way entailment adds supporting evidence; a confirmed contradiction is
    recorded for review. Similarity alone never merges, because "in 1958" and "in 1962" are
    nearly identical vectors.
    """
    models = get_models()
    nlp = models.nlp()
    created: list[Memory] = []
    touched: dict[uuid.UUID, Memory] = {}

    neighbours: list[list[tuple[Memory, float]]] = []
    for item in items:
        distance = Memory.embedding.cosine_distance(item.embedding)
        rows = db.execute(
            select(Memory, 1 - distance)
            .where(Memory.user_id == user_id)
            .order_by(distance + 0)  # exact search: the +0 keeps the approximate index out
            .limit(NEIGHBOURS)
        ).all()
        neighbours.append([(m, float(s)) for m, s in rows if s >= MIN_SIMILARITY])

    for item, near in zip(items, neighbours, strict=True):
        near = near + [
            (m, s)
            for m in created
            if (s := float(np.asarray(m.embedding) @ item.embedding)) >= MIN_SIMILARITY
        ]
        near = sorted(near, key=lambda p: -p[1])[:NEIGHBOURS]

        same = next((m for m, _ in near if _key(m.content) == _key(item.text)), None)
        doc = nlp(item.text)
        contradicted: list[tuple[Memory, float]] = []
        supported: list[tuple[Memory, float]] = []
        if same is None and near:
            relevant = [
                (m, s) for m, s in near if s >= MERGE_SIMILARITY or comparable(doc, nlp(m.content))
            ]
            pairs = [(item.text, m.content) for m, _ in relevant]
            both = models.nli(pairs + [(b, a) for a, b in pairs]) if pairs else np.zeros((0, 3))
            for i, (m, sim) in enumerate(relevant):
                forward, backward = both[i], both[len(pairs) + i]
                numbers_match = _numbers(item.text) == _numbers(m.content)
                if (
                    sim >= MERGE_SIMILARITY
                    and numbers_match
                    and min(forward[1], backward[1]) >= 0.6
                ):
                    same = m
                    break
                if (
                    sim >= SUPPORT_SIMILARITY
                    and forward[1] >= 0.8
                    and (_numbers(m.content) <= _numbers(item.text))
                ):
                    supported.append((m, float(forward[1])))
                elif comparable(doc, nlp(m.content)):
                    score = float(
                        0.5 * min(forward[0], backward[0]) + 0.25 * (forward[0] + backward[0])
                    )
                    if score >= THRESHOLD and m.status == "active":
                        contradicted.append((m, score))

        if same is not None:
            exists_already = any(
                e.chunk_id == item.chunk_id and e.excerpt_hash == _hash(item.excerpt or item.text)
                for e in same.evidence
            )
            if not exists_already:
                add_evidence(db, same, item, STATED if item.origin == "document" else SAID_IN_CHAT)
            if same.status == "outdated":
                same.status, same.status_reason = "active", None
            touched[same.id] = same
            db.flush()
            db.expire(same, ["evidence"])
            continue

        memory = Memory(
            id=uuid.uuid4(),
            user_id=user_id,
            kind=item.kind,
            content=item.text,
            origin=item.origin,
            salience=item.salience,
            embedding=item.embedding,
            event_date=item.event_date,
            status="active",
            pinned=False,
            access_count=0,
        )
        db.add(memory)
        db.flush()
        if item.origin != "manual":
            add_evidence(db, memory, item, STATED if item.origin == "document" else SAID_IN_CHAT)
        if item.entity_ids:
            db.execute(
                memory_entities.insert(),
                [{"memory_id": memory.id, "entity_id": e} for e in set(item.entity_ids)],
            )
        for m, p in supported:
            if m.status == "active":
                add_evidence(db, m, item, round(0.55 * p, 4))
                touched[m.id] = m
        for m, score in contradicted:
            a, b = sorted((m, memory), key=lambda x: str(x.id))
            db.add(
                Contradiction(
                    user_id=user_id,
                    memory_a_id=a.id,
                    memory_b_id=b.id,
                    score=round(score, 4),
                    explanation=explain(a.content, b.content),
                )
            )
            touched[m.id] = m
        created.append(memory)
        touched[memory.id] = memory

    db.flush()
    rescore(db, user_id, list(touched))
    return created


def rescore(db: Session, user_id: uuid.UUID, ids: list[uuid.UUID] | None = None) -> None:
    """Recompute importance and confidence from current evidence."""
    query = select(Memory).where(Memory.user_id == user_id)
    if ids is not None:
        query = query.where(Memory.id.in_(ids))
    memories = db.scalars(query.execution_options(populate_existing=True)).all()
    if not memories:
        return
    wanted = [m.id for m in memories]

    support: dict[uuid.UUID, dict] = defaultdict(lambda: defaultdict(list))
    for memory_id, document_id, message_id, score in db.execute(
        select(
            MemoryEvidence.memory_id,
            MemoryEvidence.document_id,
            MemoryEvidence.message_id,
            MemoryEvidence.score,
        )
        .outerjoin(Document, Document.id == MemoryEvidence.document_id)
        .where(
            MemoryEvidence.memory_id.in_(wanted),
            or_(MemoryEvidence.document_id.is_(None), Document.is_current),
        )
    ):
        support[memory_id][document_id or message_id].append(score)

    conflicts: dict[uuid.UUID, list[float]] = defaultdict(list)
    for a, b, score in db.execute(
        select(Contradiction.memory_a_id, Contradiction.memory_b_id, Contradiction.score).where(
            Contradiction.user_id == user_id, Contradiction.status == "open"
        )
    ):
        conflicts[a].append(score)
        conflicts[b].append(score)

    # Centrality: how many documents mention the memory's best-connected entity.
    spread = (
        select(
            EntityMention.entity_id,
            func.count(func.distinct(EntityMention.document_id)).label("docs"),
        )
        .where(EntityMention.user_id == user_id)
        .group_by(EntityMention.entity_id)
        .subquery()
    )
    top = db.scalar(select(func.max(spread.c.docs))) or 1
    central = dict(
        db.execute(
            select(memory_entities.c.memory_id, func.max(spread.c.docs))
            .join(spread, spread.c.entity_id == memory_entities.c.entity_id)
            .where(memory_entities.c.memory_id.in_(wanted))
            .group_by(memory_entities.c.memory_id)
        ).all()
    )

    now = datetime.now(UTC)
    for m in memories:
        last = m.last_accessed_at or m.created_at or now
        m.confidence = scoring.confidence(
            support[m.id].values(), conflicts[m.id], user_asserted=m.origin == "manual"
        )
        m.importance = scoring.importance(
            m.salience,
            len(support[m.id]),
            central.get(m.id, 0) / top if top > 1 else 0.0,
            m.access_count,
            (now - last).total_seconds() / 86400,
            m.pinned,
        )
    db.flush()


def retire_unsupported(db: Session, user_id: uuid.UUID, reason: str) -> int:
    """Mark document memories outdated when no current document supports them."""
    supported = (
        select(MemoryEvidence.id)
        .outerjoin(Document, Document.id == MemoryEvidence.document_id)
        .where(
            MemoryEvidence.memory_id == Memory.id,
            or_(MemoryEvidence.document_id.is_(None), Document.is_current),
        )
    )
    return db.execute(
        update(Memory)
        .where(
            Memory.user_id == user_id,
            Memory.origin == "document",
            Memory.status == "active",
            ~exists(supported),
        )
        .values(status="outdated", status_reason=reason)
        .execution_options(synchronize_session=False)
    ).rowcount


def delete_orphans(db: Session, user_id: uuid.UUID) -> None:
    """Remove derived memories and entities that nothing refers to any more."""
    db.execute(
        delete(Memory)
        .where(
            Memory.user_id == user_id,
            Memory.origin != "manual",
            ~exists(select(MemoryEvidence.id).where(MemoryEvidence.memory_id == Memory.id)),
        )
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(Entity)
        .where(
            Entity.user_id == user_id,
            ~exists(select(EntityMention.chunk_id).where(EntityMention.entity_id == Entity.id)),
        )
        .execution_options(synchronize_session=False)
    )


def recheck(db: Session, memory: Memory) -> None:
    """Look for contradictions after a memory's text was written or edited by the user."""
    db.execute(
        delete(Contradiction).where(
            or_(Contradiction.memory_a_id == memory.id, Contradiction.memory_b_id == memory.id)
        )
    )
    models = get_models()
    nlp = models.nlp()
    distance = Memory.embedding.cosine_distance(memory.embedding)
    near = db.scalars(
        select(Memory)
        .where(
            Memory.user_id == memory.user_id,
            Memory.id != memory.id,
            Memory.status == "active",
            distance <= 1 - MIN_SIMILARITY,
        )
        .order_by(distance + 0)
        .limit(NEIGHBOURS)
    ).all()
    doc = nlp(memory.content)
    near = [m for m in near if comparable(doc, nlp(m.content))]
    scores = contradiction_scores(models.nli, [(memory.content, m.content) for m in near])
    for m, score in zip(near, scores, strict=True):
        if score >= THRESHOLD:
            a, b = sorted((m, memory), key=lambda x: str(x.id))
            db.add(
                Contradiction(
                    user_id=memory.user_id,
                    memory_a_id=a.id,
                    memory_b_id=b.id,
                    score=round(float(score), 4),
                    explanation=explain(a.content, b.content),
                )
            )
    db.flush()
    rescore(db, memory.user_id, [memory.id, *(m.id for m in near)])


def record_use(db: Session, user_id: uuid.UUID, ids: list[uuid.UUID]) -> None:
    """Count a memory as used in an answer, which raises its importance."""
    if not ids:
        return
    db.execute(
        update(Memory)
        .where(Memory.user_id == user_id, Memory.id.in_(ids))
        .values(access_count=Memory.access_count + 1, last_accessed_at=func.now())
        .execution_options(synchronize_session=False)
    )
    rescore(db, user_id, ids)


def load(db: Session, user_id: uuid.UUID, memory_id: uuid.UUID) -> Memory | None:
    return db.scalar(
        select(Memory)
        .options(selectinload(Memory.evidence), selectinload(Memory.entities))
        .where(Memory.id == memory_id, Memory.user_id == user_id)
    )
