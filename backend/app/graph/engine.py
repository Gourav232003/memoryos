"""Knowledge graph storage and traversal."""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Entity, EntityMention, Relation, RelationEvidence
from memoryos_ml.entities import ExtractedEntity
from memoryos_ml.models import get_models
from memoryos_ml.relations import ExtractedRelation


def upsert_entities(
    db: Session, user_id: uuid.UUID, extracted: list[ExtractedEntity]
) -> dict[str, uuid.UUID]:
    """Insert or update entities. Returns normalised name -> id."""
    if not extracted:
        return {}
    norms = [e.norm for e in extracted]
    known = {
        e.norm: e
        for e in db.scalars(select(Entity).where(Entity.user_id == user_id, Entity.norm.in_(norms)))
    }
    fresh = [e for e in extracted if e.norm not in known]
    for e, vector in zip(fresh, get_models().embed([e.name for e in fresh]), strict=True):
        row = Entity(
            id=uuid.uuid4(),
            user_id=user_id,
            name=e.name[:200],
            norm=e.norm[:200],
            type=e.type,
            score=e.score,
            embedding=vector,
        )
        db.add(row)
        known[e.norm] = row
    for e in extracted:
        row = known[e.norm]
        row.score = max(row.score, e.score)
        if row.type == "concept" and e.type != "concept":
            row.type = e.type
    db.flush()
    return {norm: row.id for norm, row in known.items()}


def add_mentions(
    db: Session,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
    extracted: list[ExtractedEntity],
    ids: dict[str, uuid.UUID],
) -> None:
    rows = [
        {
            "user_id": user_id,
            "document_id": document_id,
            "chunk_id": chunk_ids[chunk],
            "entity_id": ids[e.norm],
            "count": count,
        }
        for e in extracted
        for chunk, count in e.chunk_counts.items()
    ]
    if rows:
        db.execute(insert(EntityMention).on_conflict_do_nothing(), rows)


def add_relations(
    db: Session,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
    extracted: list[ExtractedRelation],
    ids: dict[str, uuid.UUID],
) -> None:
    for r in extracted:
        source, target = ids.get(r.source), ids.get(r.target)
        if source is None or target is None or source == target:
            continue
        relation_id = db.scalar(
            insert(Relation)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                source_id=source,
                target_id=target,
                type=r.type,
                confidence=r.confidence,
            )
            .on_conflict_do_update(
                index_elements=["source_id", "target_id", "type"], set_={"type": r.type}
            )
            .returning(Relation.id)
        )
        db.execute(
            insert(RelationEvidence)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                relation_id=relation_id,
                chunk_id=chunk_ids[r.chunk],
                document_id=document_id,
                excerpt=r.sentence[:1000],
                confidence=r.confidence,
            )
            .on_conflict_do_nothing()
        )


def refresh_relations(db: Session, user_id: uuid.UUID) -> None:
    """Drop unsupported relations and recombine confidence from the best excerpt per document."""
    per_document: dict[uuid.UUID, dict[uuid.UUID, float]] = defaultdict(dict)
    for relation_id, document_id, conf in db.execute(
        select(
            RelationEvidence.relation_id,
            RelationEvidence.document_id,
            func.max(RelationEvidence.confidence),
        )
        .where(RelationEvidence.user_id == user_id)
        .group_by(RelationEvidence.relation_id, RelationEvidence.document_id)
    ):
        per_document[relation_id][document_id] = conf
    for relation in db.scalars(select(Relation).where(Relation.user_id == user_id)):
        scores = per_document.get(relation.id)
        if not scores:
            db.delete(relation)
            continue
        doubt = 1.0
        for c in scores.values():
            doubt *= 1 - c
        relation.confidence = round(min(0.99, 1 - doubt), 4)
    db.flush()
