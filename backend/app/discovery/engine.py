"""Knowledge discovery: topics, document connections, gaps, recommendations and paths."""

from __future__ import annotations

import math
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import combinations

import networkx as nx
import numpy as np
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.config import EMBEDDING_DIM
from app.db.models import (
    Chunk,
    Document,
    DocumentLink,
    Entity,
    EntityMention,
    Memory,
    Relation,
    RetrievalEvent,
    Topic,
    User,
    memory_entities,
)
from memoryos_ml.clustering import cluster_topics
from memoryos_ml.recommend import ConceptFeatures, interest_profile, recommend

WEAK_RELEVANCE = 0.3  # best passage below this: the library could not really answer


# -- stored insights ------------------------------------------------------------------------
def refresh(db: Session, user_id: uuid.UUID) -> None:
    """Rebuild topics and document links. Runs after each batch of ingestion or deletion."""
    from app.ingestion.pipeline import lock_user

    lock_user(db, user_id)
    rows = db.execute(
        select(Chunk.id, Chunk.document_id, Chunk.embedding, Chunk.text)
        .where(Chunk.user_id == user_id, Chunk.active, ~Chunk.flagged)
        .order_by(Chunk.document_id, Chunk.ordinal)
    ).all()
    vectors = np.array([r.embedding for r in rows], dtype=np.float32).reshape(-1, EMBEDDING_DIM)
    concepts: dict[uuid.UUID, list[str]] = defaultdict(list)
    spread: dict[str, set[uuid.UUID]] = defaultdict(set)
    by_document: dict[uuid.UUID, Counter] = defaultdict(Counter)
    for chunk_id, document_id, name, count in db.execute(
        select(EntityMention.chunk_id, EntityMention.document_id, Entity.name, EntityMention.count)
        .join(Entity, Entity.id == EntityMention.entity_id)
        .where(EntityMention.user_id == user_id)
    ):
        concepts[chunk_id].append(name)
        spread[name].add(document_id)
        by_document[document_id][name] += count

    db.execute(delete(Topic).where(Topic.user_id == user_id))
    for t in cluster_topics(vectors, [concepts[r.id] for r in rows]) if len(rows) >= 3 else []:
        members = [rows[i] for i in t.members]
        topic = Topic(
            id=uuid.uuid4(),
            user_id=user_id,
            label=t.label[:200],
            keywords=t.keywords,
            chunk_count=len(members),
            document_count=len({m.document_id for m in members}),
            cohesion=t.cohesion,
            centroid=t.centroid,
        )
        db.add(topic)
        db.flush()
        db.execute(
            update(Chunk).where(Chunk.id.in_([m.id for m in members])).values(topic_id=topic.id)
        )

    db.execute(delete(DocumentLink).where(DocumentLink.user_id == user_id))
    db.add_all(_document_links(user_id, rows, vectors, spread, by_document))
    db.execute(update(User).where(User.id == user_id).values(insights_stale=False))


def _document_links(user_id, rows, vectors, spread, by_document) -> list[DocumentLink]:
    """Connect documents by rare shared concepts and by their closest pair of passages.

    `surprise` is high when two documents share something specific although they are not about
    the same thing overall: those are the connections a reader is likely to have missed.
    """
    index: dict[uuid.UUID, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        index[r.document_id].append(i)
    documents = list(index)
    if len(documents) < 2:
        return []
    centres = {}
    for d, members in index.items():
        c = vectors[members].mean(axis=0)
        centres[d] = c / (np.linalg.norm(c) + 1e-9)
    n = len(documents)
    links = []
    for a, b in combinations(documents, 2):
        similarity = float(centres[a] @ centres[b])
        shared = {
            name: math.log((n + 1) / len(spread[name]))
            for name in by_document[a].keys() & by_document[b].keys()
        }
        grid = vectors[index[a]] @ vectors[index[b]].T
        i, j = np.unravel_index(int(grid.argmax()), grid.shape)
        closest = float(grid[i, j])
        overlap = 1 - math.exp(-sum(shared.values()) / 3)
        score = 0.55 * overlap + 0.45 * max(0.0, closest)
        if score < 0.38 or (not shared and closest < 0.55):
            continue
        links.append(
            DocumentLink(
                user_id=user_id,
                document_a_id=a,
                document_b_id=b,
                score=round(score, 4),
                similarity=round(similarity, 4),
                surprise=round(max(0.0, score * (1 - max(0.0, similarity))), 4),
                shared=sorted(shared, key=lambda s: (-shared[s], s))[:8],
                excerpt_a=rows[index[a][i]].text[:600],
                excerpt_b=rows[index[b][j]].text[:600],
            )
        )
    # Keep the graph readable: each document's strongest links only.
    kept, degree = [], Counter()
    for link in sorted(links, key=lambda x: -x.score):
        if degree[link.document_a_id] < 8 or degree[link.document_b_id] < 8:
            degree.update((link.document_a_id, link.document_b_id))
            kept.append(link)
    return kept


# -- concept coverage -------------------------------------------------------------------------
@dataclass
class Coverage:
    id: uuid.UUID
    name: str
    type: str
    embedding: np.ndarray
    mentions: int
    documents: int
    memories: int
    defined: bool
    depth: float


def coverage(db: Session, user_id: uuid.UUID) -> dict[uuid.UUID, Coverage]:
    """How deeply each concept is covered, from 0 (named in passing) to 1."""
    mentions = {
        r.entity_id: r
        for r in db.execute(
            select(
                EntityMention.entity_id,
                func.sum(EntityMention.count).label("n"),
                func.count(func.distinct(EntityMention.document_id)).label("docs"),
            )
            .where(EntityMention.user_id == user_id)
            .group_by(EntityMention.entity_id)
        )
    }
    held: dict[uuid.UUID, list[tuple[str, str]]] = defaultdict(list)
    for entity_id, kind, content in db.execute(
        select(memory_entities.c.entity_id, Memory.kind, Memory.content)
        .join(Memory, Memory.id == memory_entities.c.memory_id)
        .where(Memory.user_id == user_id, Memory.status == "active")
    ):
        held[entity_id].append((kind, content))
    out = {}
    for e in db.scalars(select(Entity).where(Entity.user_id == user_id)):
        m = mentions.get(e.id)
        if m is None:
            continue
        # Defined means a definition opens with this concept as its subject.
        head = re.compile(rf"^(the |an? )?{re.escape(e.name)}s?\b", re.I)
        defined = any(k == "definition" and head.match(c) for k, c in held[e.id])
        depth = (
            0.5 * (1 - math.exp(-len(held[e.id]) / 3))
            + 0.3 * defined
            + 0.2 * (1 - math.exp(-(int(m.docs) - 1) / 1.5))
        )
        out[e.id] = Coverage(
            e.id, e.name, e.type, np.asarray(e.embedding), int(m.n), int(m.docs),
            len(held[e.id]), defined, round(depth, 4),
        )  # fmt: skip
    return out


def _questions(db: Session, user_id: uuid.UUID, limit: int = 200) -> list[RetrievalEvent]:
    return list(
        db.scalars(
            select(RetrievalEvent)
            .where(RetrievalEvent.user_id == user_id)
            .order_by(RetrievalEvent.created_at.desc())
            .limit(limit)
        )
    )


def gaps(db: Session, user_id: uuid.UUID, limit: int = 12) -> list[dict]:
    """Concepts met often or asked about, but thinly covered."""
    cover = coverage(db, user_id)
    concepts = [c for c in cover.values() if c.type == "concept"]
    if not concepts:
        return []
    asked: Counter = Counter()
    unanswered: Counter = Counter()
    for q in _questions(db, user_id):
        lowered = f" {q.query.lower()} "
        for c in concepts:
            if re.search(rf"\b{re.escape(c.name.lower())}", lowered):
                asked[c.id] += 1
                if not q.answered:
                    unanswered[c.id] += 1
    out = []
    for c in concepts:
        exposure = 1 - math.exp(-(c.mentions - 1) / 3)
        demand = 1 - math.exp(-(asked[c.id] + 2 * unanswered[c.id]) / 2)
        score = (1 - c.depth) * (0.65 * exposure + 0.35 * demand)
        if c.depth > 0.6 or score < 0.2:
            continue
        reasons = [
            f"mentioned {c.mentions} times in {c.documents} document{'s'[: c.documents > 1]}"
        ]
        if not c.defined:
            reasons.append("never defined")
        if not c.memories:
            reasons.append("no facts stored about it")
        if asked[c.id]:
            reasons.append(f"you asked about it {asked[c.id]} time{'s'[: asked[c.id] > 1]}")
        if unanswered[c.id]:
            reasons.append(f"{unanswered[c.id]} of those could not be answered")
        out.append(
            {
                "entity_id": c.id, "name": c.name, "score": round(score, 4), "depth": c.depth,
                "mentions": c.mentions, "documents": c.documents, "memories": c.memories,
                "defined": c.defined, "asked": asked[c.id], "unanswered": unanswered[c.id],
                "reasons": reasons,
            }
        )  # fmt: skip
    return sorted(out, key=lambda g: (-g["score"], g["name"]))[:limit]


def unanswered_questions(db: Session, user_id: uuid.UUID, limit: int = 8) -> list[dict]:
    """Questions the library could not answer, with near-identical wordings grouped."""
    groups: list[tuple[RetrievalEvent, int]] = []
    for q in _questions(db, user_id):
        if q.answered:
            continue
        for i, (first, n) in enumerate(groups):
            if float(np.asarray(first.embedding) @ np.asarray(q.embedding)) > 0.85:
                groups[i] = (first, n + 1)
                break
        else:
            groups.append((q, 1))
    groups.sort(key=lambda g: (-g[1], -g[0].created_at.timestamp()))
    return [
        {"question": q.query, "times": n, "last_asked": q.created_at} for q, n in groups[:limit]
    ]


# -- recommendations -------------------------------------------------------------------------
def recommendations(db: Session, user_id: uuid.UUID, limit: int = 8) -> list[dict]:
    cover = coverage(db, user_id)
    concepts = [c for c in cover.values() if c.type == "concept"]
    if not concepts:
        return []
    now = datetime.now(UTC)
    vectors, ages, weights = [], [], []
    for embedding, created in db.execute(
        select(Document.embedding, Document.created_at).where(
            Document.user_id == user_id, Document.is_current, Document.status == "ready"
        )
    ):
        vectors.append(np.asarray(embedding))
        ages.append((now - created).total_seconds() / 86400)
        weights.append(1.0)
    for q in _questions(db, user_id, 100):
        vectors.append(np.asarray(q.embedding))
        ages.append((now - q.created_at).total_seconds() / 86400)
        weights.append(1.5)  # a question is a stronger signal than an upload
    if not vectors:
        return []
    profile = interest_profile(np.stack(vectors), np.array(ages), np.array(weights))

    neighbours: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for source, target in db.execute(
        select(Relation.source_id, Relation.target_id).where(Relation.user_id == user_id)
    ):
        neighbours[source].append(target)
        neighbours[target].append(source)
    features = []
    for c in concepts:
        near = [cover[n].depth for n in neighbours[c.id] if n in cover]
        if c.depth > 0.7 or not near:
            continue
        connected = sum(d >= 0.4 for d in near) / len(near)
        features.append(ConceptFeatures(str(c.id), c.embedding, c.depth, connected))
    out = []
    for r in recommend(profile, features, k=limit):
        c = cover[uuid.UUID(r.id)]
        links = sorted({n for n in neighbours[c.id] if n in cover}, key=lambda n: -cover[n].depth)[
            :3
        ]
        out.append(
            {
                "entity_id": c.id, "name": c.name, "score": r.score, "interest": r.interest,
                "novelty": r.novelty, "connectivity": r.connectivity,
                "related_to": [cover[n].name for n in links],
            }
        )  # fmt: skip
    return out


# -- learning paths ----------------------------------------------------------------------------
def learning_path(
    db: Session, user_id: uuid.UUID, target_id: uuid.UUID, limit: int = 8
) -> list[dict] | None:
    """An order in which to study the concepts around a target.

    Broader concepts come before what they include, and requirements before what needs them.
    Cycles in the extracted graph are broken at their least confident relation.
    """
    cover = coverage(db, user_id)
    if target_id not in cover:
        return None
    order = nx.DiGraph()  # edge u -> v: study u before v
    order.add_node(target_id)
    for r in db.scalars(select(Relation).where(Relation.user_id == user_id)):
        if r.source_id not in cover or r.target_id not in cover:
            continue
        if r.type == "includes":
            edge = (r.source_id, r.target_id)
        elif r.type in {"requires", "uses"} or r.type == "part_of":
            edge = (r.target_id, r.source_id)
        else:
            continue
        if not order.has_edge(*edge) or order.edges[edge]["confidence"] < r.confidence:
            order.add_edge(*edge, confidence=r.confidence, type=r.type)
    while True:
        try:
            cycle = nx.find_cycle(order)
        except nx.NetworkXNoCycle:
            break
        weakest = min(cycle, key=lambda e: order.edges[e[0], e[1]]["confidence"])
        order.remove_edge(*weakest[:2])

    before = nx.single_source_shortest_path_length(order.reverse(copy=False), target_id, cutoff=3)
    after = nx.single_source_shortest_path_length(order, target_id, cutoff=1)
    ranked_before = sorted(before, key=lambda n: (before[n], -cover[n].mentions))
    ranked_after = sorted(
        (n for n in after if n != target_id), key=lambda n: (cover[n].depth, -cover[n].mentions)
    )
    room = limit - min(len(ranked_after), 3)
    chosen = set(ranked_before[: max(room, 1)])
    chosen.update(ranked_after[: limit - len(chosen)])
    position = {n: i for i, n in enumerate(nx.topological_sort(order.subgraph(chosen)))}

    steps = []
    for n in sorted(chosen, key=position.__getitem__):
        c = cover[n]
        reading = db.execute(
            select(Document.id, Document.title, func.sum(EntityMention.count).label("n"))
            .join(EntityMention, EntityMention.document_id == Document.id)
            .where(EntityMention.entity_id == n, Document.is_current)
            .group_by(Document.id, Document.title)
            .order_by(func.sum(EntityMention.count).desc(), Document.title)
            .limit(3)
        ).all()
        steps.append(
            {
                "entity_id": n,
                "name": c.name,
                "role": "target" if n == target_id else ("before" if n in before else "after"),
                "depth": c.depth,
                "status": "known" if c.depth >= 0.6 else "partial" if c.depth >= 0.3 else "new",
                "documents": [
                    {"id": r.id, "title": r.title, "mentions": int(r.n)} for r in reading
                ],
            }
        )
    return steps
