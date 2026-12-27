"""Hybrid retrieval: vector search and BM25, rank fusion, metadata filters, reranking."""

from __future__ import annotations

import math
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import numpy as np
from sqlalchemy import String, bindparam, func, literal, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app.core.cache import cached_query_embedding
from app.db.models import Chunk, Document, Memory, MemoryEvidence, Message
from memoryos_ml.chunking import in_context
from memoryos_ml.models import get_models

CANDIDATES = 40
RERANKED = 30
RRF_K = 60
BM25_K1, BM25_B = 1.2, 0.75
# Below this many rows per user an exact scan is fast and has perfect recall.
EXACT_LIMIT = 20_000

Mode = Literal["hybrid", "vector", "keyword"]


@dataclass
class Filters:
    document_ids: list[uuid.UUID] | None = None
    file_types: list[str] | None = None
    tags: list[str] | None = None
    topic_id: uuid.UUID | None = None
    since: datetime | None = None
    until: datetime | None = None


@dataclass
class Hit:
    kind: str  # chunk | memory | message
    id: uuid.UUID
    text: str
    score: float  # calibrated relevance in [0, 1]
    title: str
    document_id: uuid.UUID | None = None
    heading: str | None = None
    page: int | None = None
    created_at: datetime | None = None
    flagged: bool = False
    confidence: float | None = None
    vector_rank: int | None = None
    keyword_rank: int | None = None
    similarity: float = 0.0  # cosine to the query, kept when reranking replaces the score
    fused: float = 0.0
    extra: dict = field(default_factory=dict)


@dataclass
class SearchResult:
    hits: list[Hit]
    timings: dict[str, float]
    embedding: np.ndarray


def embed_query(query: str) -> np.ndarray:
    models = get_models()
    return cached_query_embedding(query, models.config.embedding, lambda t: models.embed([t])[0])


# -- candidate generation ---------------------------------------------------------------
def _chunk_filter(user_id: uuid.UUID, f: Filters):
    where = [Chunk.user_id == user_id, Chunk.active]
    if f.document_ids is not None:
        where.append(Chunk.document_id.in_(f.document_ids))
    if f.topic_id:
        where.append(Chunk.topic_id == f.topic_id)
    if f.file_types:
        where.append(Document.file_type.in_(f.file_types))
    if f.tags:
        where.append(Document.tags.op("&&")(bindparam("tags", f.tags, type_=ARRAY(String))))
    if f.since:
        where.append(Document.created_at >= f.since)
    if f.until:
        where.append(Document.created_at < f.until)
    return where


def _vector_order(db: Session, column, vector, owned: int):
    distance = column.cosine_distance(vector)
    if owned <= EXACT_LIMIT:
        return distance + 0  # an expression the HNSW index cannot serve
    version = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    db.execute(text("SET LOCAL hnsw.ef_search = 400"))
    if tuple(int(p) for p in version.split(".")[:2]) >= (0, 8):
        # Keep scanning past other users' rows until enough of this user's are found.
        db.execute(text("SET LOCAL hnsw.iterative_scan = 'relaxed_order'"))
    return distance


def vector_chunks(
    db: Session, user_id: uuid.UUID, vector: np.ndarray, f: Filters, limit: int = CANDIDATES
) -> list[uuid.UUID]:
    owned = db.scalar(select(func.count()).select_from(Chunk).where(Chunk.user_id == user_id))
    order = _vector_order(db, Chunk.embedding, vector, owned or 0)
    return list(
        db.scalars(
            select(Chunk.id)
            .join(Document, Document.id == Chunk.document_id)
            .where(*_chunk_filter(user_id, f))
            .order_by(order)
            .limit(limit)
        )
    )


_BM25 = """
WITH terms AS (
  SELECT DISTINCT lexeme FROM unnest(to_tsvector('english', :query))
), stats AS (
  SELECT count(*)::float AS n, coalesce(avg({length}), 1)::float AS avgdl
  FROM {table} t WHERE t.user_id = :user_id AND {active}
), hits AS (
  SELECT t.id, {length}::float AS dl, u.lexeme, cardinality(u.positions)::float AS tf
  FROM {table} t CROSS JOIN LATERAL unnest(t.tsv) u
  WHERE t.user_id = :user_id AND {active}
    AND t.tsv @@ (SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery FROM terms)
    AND u.lexeme IN (SELECT lexeme FROM terms)
), df AS (
  SELECT lexeme, count(*)::float AS df FROM hits GROUP BY lexeme
)
SELECT h.id, sum(
  ln(1 + (s.n - d.df + 0.5) / (d.df + 0.5)) * h.tf * (:k1 + 1)
  / (h.tf + :k1 * (1 - :b + :b * h.dl / s.avgdl))
) AS score
FROM hits h JOIN df d USING (lexeme) CROSS JOIN stats s
{restrict}
GROUP BY h.id ORDER BY score DESC, h.id LIMIT :limit
"""


def _bm25(db, table, length, active, query, user_id, limit, allowed=None) -> list[uuid.UUID]:
    """Exact BM25 over the lexeme positions PostgreSQL already stores.

    `table`, `length` and `active` are constants from this module, never user input.
    """
    params = {
        "query": query, "user_id": user_id, "k1": BM25_K1, "b": BM25_B, "limit": limit,
    }  # fmt: skip
    restrict = ""
    if allowed is not None:
        restrict = "WHERE h.id = ANY(:allowed)"
        params["allowed"] = allowed
    sql = _BM25.format(table=table, length=length, active=active, restrict=restrict)
    return [row.id for row in db.execute(text(sql), params)]


def keyword_chunks(
    db: Session, user_id: uuid.UUID, query: str, f: Filters, limit: int = CANDIDATES
) -> list[uuid.UUID]:
    allowed = None
    if f != Filters():
        allowed = list(
            db.scalars(
                select(Chunk.id)
                .join(Document, Document.id == Chunk.document_id)
                .where(*_chunk_filter(user_id, f))
            )
        )
    return _bm25(db, "chunks", "t.word_count", "t.active", query, user_id, limit, allowed)


# -- fusion and ranking -------------------------------------------------------------------
def fuse(*rankings: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    """Reciprocal rank fusion: robust because it ignores the incomparable raw scores."""
    scores: dict[uuid.UUID, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1 / (RRF_K + rank)
    return dict(scores)


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


def rerank_hits(query: str, hits: list[Hit]) -> list[Hit]:
    passages = [
        in_context(h.title, h.heading, h.text) if h.kind == "chunk" else h.text for h in hits
    ]
    for h, logit in zip(hits, get_models().rerank(query, passages), strict=True):
        h.score = round(sigmoid(float(logit)), 4)
    return sorted(hits, key=lambda h: (-h.score, -h.fused))


def search_chunks(
    db: Session,
    user_id: uuid.UUID,
    query: str,
    filters: Filters | None = None,
    k: int = 10,
    mode: Mode = "hybrid",
    rerank: bool = True,
) -> SearchResult:
    f = filters or Filters()
    timings: dict[str, float] = {}

    def timed(name, fn):
        start = time.perf_counter()
        out = fn()
        timings[name] = round((time.perf_counter() - start) * 1000, 1)
        return out

    vector = timed("embed", lambda: embed_query(query))
    by_vector = (
        timed("vector", lambda: vector_chunks(db, user_id, vector, f)) if mode != "keyword" else []
    )
    by_keyword = (
        timed("keyword", lambda: keyword_chunks(db, user_id, query, f)) if mode != "vector" else []
    )
    fused = fuse(by_vector, by_keyword)
    top = sorted(fused, key=lambda i: (-fused[i], str(i)))[: max(RERANKED, k)]
    rows = {
        c.id: (c, title, created)
        for c, title, created in db.execute(
            select(Chunk, Document.title, Document.created_at)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.id.in_(top), Chunk.user_id == user_id)
        )
    }
    v_rank = {i: r for r, i in enumerate(by_vector, start=1)}
    k_rank = {i: r for r, i in enumerate(by_keyword, start=1)}
    hits = []
    for i in top:
        c, title, created = rows[i]
        cosine = float(np.asarray(c.embedding) @ vector)
        hits.append(
            Hit(
                kind="chunk",
                id=c.id,
                text=c.text,
                score=round(max(0.0, cosine), 4),
                title=title,
                document_id=c.document_id,
                heading=c.heading,
                page=c.page,
                created_at=created,
                flagged=c.flagged,
                vector_rank=v_rank.get(i),
                keyword_rank=k_rank.get(i),
                similarity=round(max(0.0, cosine), 4),
                fused=round(fused[i], 5),
            )
        )
    if rerank and hits:
        hits = timed("rerank", lambda: rerank_hits(query, hits))
    return SearchResult(hits[:k], timings, vector)


def search_memories(
    db: Session,
    user_id: uuid.UUID,
    query: str,
    k: int = 6,
    since: datetime | None = None,
    until: datetime | None = None,
    rerank: bool = True,
) -> list[Hit]:
    """Active memories by meaning and keywords. Relevance decides; importance breaks near-ties."""
    vector = embed_query(query)
    where = [Memory.user_id == user_id, Memory.status == "active"]
    if since:
        where.append(Memory.created_at >= since)
    if until:
        where.append(Memory.created_at < until)
    owned = db.scalar(select(func.count()).select_from(Memory).where(Memory.user_id == user_id))
    order = _vector_order(db, Memory.embedding, vector, owned or 0)
    by_vector = list(db.scalars(select(Memory.id).where(*where).order_by(order).limit(20)))
    by_keyword = _bm25(
        db, "memories", "length(t.tsv)", "t.status = 'active'", query, user_id, 20,
    )  # fmt: skip
    fused = fuse(by_vector, by_keyword)
    rows = db.scalars(select(Memory).where(*where, Memory.id.in_(list(fused)))).all()
    sources: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}
    for memory_id, document_id, title in db.execute(
        select(MemoryEvidence.memory_id, Document.id, Document.title)
        .join(Document, Document.id == MemoryEvidence.document_id)
        .where(MemoryEvidence.memory_id.in_([m.id for m in rows]), Document.is_current)
        .order_by(MemoryEvidence.score)
    ):
        sources[memory_id] = (document_id, title)
    hits = [
        Hit(
            kind="memory",
            id=m.id,
            text=m.content,
            score=round(max(0.0, float(np.asarray(m.embedding) @ vector)), 4),
            title=sources.get(m.id, (None, None))[1]
            or ("Something you told me" if m.origin != "document" else "Saved memory"),
            document_id=sources.get(m.id, (None, None))[0],
            created_at=m.created_at,
            confidence=m.confidence,
            fused=round(fused[m.id], 5),
            extra={"kind": m.kind, "importance": m.importance, "origin": m.origin},
        )
        for m in rows
    ]
    hits.sort(key=lambda h: -h.fused)
    if rerank and hits:
        hits = rerank_hits(query, hits[:20])
        hits.sort(key=lambda h: -(h.score * (0.9 + 0.1 * h.extra["importance"])))
    return hits[:k]


def search_messages(
    db: Session,
    user_id: uuid.UUID,
    query: str,
    exclude_conversation: uuid.UUID | None = None,
    k: int = 3,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[Hit]:
    """Things the user said in earlier conversations."""
    vector = embed_query(query)
    distance = Message.embedding.cosine_distance(vector)
    where = [
        Message.user_id == user_id,
        Message.role == "user",
        Message.embedding.is_not(None),
        distance < literal(0.6),
    ]
    if exclude_conversation:
        where.append(Message.conversation_id != exclude_conversation)
    if since:
        where.append(Message.created_at >= since)
    if until:
        where.append(Message.created_at < until)
    return [
        Hit(
            kind="message",
            id=m.id,
            text=m.content,
            score=round(1 - float(d), 4),
            title="An earlier conversation",
            created_at=m.created_at,
            extra={"conversation_id": str(m.conversation_id)},
        )
        for m, d in db.execute(
            select(Message, distance).where(*where).order_by(distance + 0).limit(k)
        )
    ]
