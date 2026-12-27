"""Read models for the knowledge graph."""

from __future__ import annotations

import uuid
from collections import defaultdict

import networkx as nx
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.db.models import (
    Document,
    Entity,
    EntityMention,
    Memory,
    Relation,
    RelationEvidence,
    memory_entities,
)


def _entity(db: Session, user_id: uuid.UUID, entity_id: uuid.UUID) -> Entity:
    e = db.scalar(select(Entity).where(Entity.id == entity_id, Entity.user_id == user_id))
    if e is None:
        raise NotFound("Not found in your knowledge graph")
    return e


def _weights(db: Session, user_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, int]]:
    return {
        e: (int(n), int(d))
        for e, n, d in db.execute(
            select(
                EntityMention.entity_id,
                func.sum(EntityMention.count),
                func.count(func.distinct(EntityMention.document_id)),
            )
            .where(EntityMention.user_id == user_id)
            .group_by(EntityMention.entity_id)
        )
    }


def subgraph(
    db: Session,
    user_id: uuid.UUID,
    centre: uuid.UUID | None = None,
    depth: int = 1,
    types: list[str] | None = None,
    include_documents: bool = False,
    limit: int = 80,
) -> dict:
    """The most connected part of the graph, or the neighbourhood of one entity."""
    weights = _weights(db, user_id)
    entities = {
        e.id: e
        for e in db.scalars(select(Entity).where(Entity.user_id == user_id))
        if e.id in weights and (not types or e.type in types or e.id == centre)
    }
    relations = [
        r
        for r in db.scalars(select(Relation).where(Relation.user_id == user_id))
        if r.source_id in entities and r.target_id in entities
    ]
    degree: dict[uuid.UUID, float] = defaultdict(float)
    adjacent: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for r in relations:
        for a, b in ((r.source_id, r.target_id), (r.target_id, r.source_id)):
            degree[a] += r.confidence
            adjacent[a].add(b)

    def rank(i: uuid.UUID):
        return (-(degree[i] + weights[i][0] ** 0.5), entities[i].norm)

    if centre is not None:
        _entity(db, user_id, centre)
        chosen, frontier = {centre}, {centre}
        for _ in range(depth):
            reached = {n for f in frontier for n in adjacent[f]} - chosen
            frontier = set(sorted(reached, key=rank)[: max(0, limit - len(chosen))])
            chosen |= frontier
    else:
        connected = sorted((i for i in entities if degree[i] > 0), key=rank)
        chosen = set(connected[:limit])
    nodes = [
        {
            "id": i,
            "name": entities[i].name,
            "type": entities[i].type,
            "mentions": weights[i][0],
            "documents": weights[i][1],
            "degree": len(adjacent[i]),
        }
        for i in sorted(chosen & entities.keys(), key=rank)
    ]
    edges = [
        {
            "id": r.id,
            "source": r.source_id,
            "target": r.target_id,
            "type": r.type,
            "confidence": r.confidence,
        }
        for r in relations
        if r.source_id in chosen and r.target_id in chosen
    ]
    if include_documents and chosen:
        rows = db.execute(
            select(
                Document.id, Document.title, EntityMention.entity_id, func.sum(EntityMention.count)
            )
            .join(EntityMention, EntityMention.document_id == Document.id)
            .where(EntityMention.entity_id.in_(chosen), Document.user_id == user_id)
            .group_by(Document.id, Document.title, EntityMention.entity_id)
        ).all()
        by_doc: dict[uuid.UUID, list] = defaultdict(list)
        for i, title, entity_id, n in rows:
            by_doc[i].append((title, entity_id, int(n)))
        for i, links in by_doc.items():
            nodes.append(
                {
                    "id": i, "name": links[0][0], "type": "document",
                    "mentions": sum(x[2] for x in links), "documents": 1, "degree": len(links),
                }
            )  # fmt: skip
            for _, entity_id, _ in sorted(links, key=lambda x: -x[2])[:6]:
                edges.append(
                    {
                        "id": f"{i}:{entity_id}", "source": i, "target": entity_id,
                        "type": "mentions", "confidence": 1.0,
                    }
                )  # fmt: skip
    return {
        "nodes": nodes,
        "edges": edges,
        "total_entities": len(weights),
        "total_relations": db.scalar(
            select(func.count()).select_from(Relation).where(Relation.user_id == user_id)
        ),
    }


def find(db: Session, user_id: uuid.UUID, q: str, limit: int = 12) -> list[dict]:
    weights = _weights(db, user_id)
    pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = db.scalars(
        select(Entity).where(Entity.user_id == user_id, Entity.name.ilike(pattern)).limit(200)
    ).all()
    rows = sorted(
        (e for e in rows if e.id in weights),
        key=lambda e: (not e.name.lower().startswith(q.lower()), -weights[e.id][0], e.name),
    )
    return [
        {"id": e.id, "name": e.name, "type": e.type, "mentions": weights[e.id][0]}
        for e in rows[:limit]
    ]


def detail(db: Session, user_id: uuid.UUID, entity_id: uuid.UUID) -> dict:
    e = _entity(db, user_id, entity_id)
    names = dict(db.execute(select(Entity.id, Entity.name).where(Entity.user_id == user_id)).all())
    relations = db.scalars(
        select(Relation)
        .where(or_(Relation.source_id == e.id, Relation.target_id == e.id))
        .order_by(Relation.confidence.desc())
        .limit(40)
    ).all()
    evidence: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for relation_id, excerpt, document_id, title in db.execute(
        select(RelationEvidence.relation_id, RelationEvidence.excerpt, Document.id, Document.title)
        .join(Document, Document.id == RelationEvidence.document_id)
        .where(RelationEvidence.relation_id.in_([r.id for r in relations]))
        .order_by(RelationEvidence.confidence.desc())
    ):
        if len(evidence[relation_id]) < 3:
            evidence[relation_id].append(
                {"excerpt": excerpt, "document_id": document_id, "title": title}
            )
    documents = db.execute(
        select(Document.id, Document.title, func.sum(EntityMention.count).label("n"))
        .join(EntityMention, EntityMention.document_id == Document.id)
        .where(EntityMention.entity_id == e.id)
        .group_by(Document.id, Document.title)
        .order_by(func.sum(EntityMention.count).desc())
        .limit(10)
    ).all()
    memories = db.scalars(
        select(Memory)
        .join(memory_entities, memory_entities.c.memory_id == Memory.id)
        .where(memory_entities.c.entity_id == e.id, Memory.status == "active")
        .order_by(Memory.importance.desc())
        .limit(8)
    ).all()
    return {
        "id": e.id,
        "name": e.name,
        "type": e.type,
        "first_seen": e.created_at,
        "mentions": sum(int(d.n) for d in documents),
        "documents": [{"id": d.id, "title": d.title, "mentions": int(d.n)} for d in documents],
        "memories": [
            {"id": m.id, "content": m.content, "kind": m.kind, "confidence": m.confidence}
            for m in memories
        ],
        "relations": [
            {
                "id": r.id,
                "type": r.type,
                "confidence": r.confidence,
                "source": {"id": r.source_id, "name": names[r.source_id]},
                "target": {"id": r.target_id, "name": names[r.target_id]},
                "evidence": evidence[r.id],
            }
            for r in relations
        ],
    }


def path(db: Session, user_id: uuid.UUID, a: uuid.UUID, b: uuid.UUID) -> dict:
    """The most reliable chain of relations between two entities."""
    first, last = _entity(db, user_id, a), _entity(db, user_id, b)
    g = nx.Graph()
    g.add_nodes_from((first.id, last.id))
    for r in db.scalars(select(Relation).where(Relation.user_id == user_id)):
        cost = 1.5 - r.confidence
        if not g.has_edge(r.source_id, r.target_id) or (
            g.edges[r.source_id, r.target_id]["cost"] > cost
        ):
            g.add_edge(r.source_id, r.target_id, cost=cost, relation=r)
    try:
        nodes = nx.shortest_path(g, first.id, last.id, weight="cost")
    except nx.NetworkXNoPath:
        return {"nodes": [], "edges": []}
    rows = {e.id: e for e in db.scalars(select(Entity).where(Entity.id.in_(nodes)))}
    edges = [g.edges[u, v]["relation"] for u, v in zip(nodes, nodes[1:], strict=False)]
    return {
        "nodes": [{"id": n, "name": rows[n].name, "type": rows[n].type} for n in nodes],
        "edges": [
            {
                "source": r.source_id,
                "target": r.target_id,
                "type": r.type,
                "confidence": r.confidence,
            }
            for r in edges
        ],
    }


def remove_entity(db: Session, user_id: uuid.UUID, entity_id: uuid.UUID) -> None:
    _entity(db, user_id, entity_id)
    db.execute(delete(Entity).where(Entity.id == entity_id, Entity.user_id == user_id))
    db.commit()
