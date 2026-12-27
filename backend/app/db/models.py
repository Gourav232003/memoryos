"""Database models. Every table that holds user data carries an indexed user_id."""

from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, deferred, mapped_column, relationship

from app.core.config import EMBEDDING_DIM


class Base(DeclarativeBase):
    pass


def _id():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _fk(target: str, **kw):
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete=kw.pop("ondelete", "CASCADE")), **kw
    )


def _now(**kw):
    return mapped_column(DateTime(timezone=True), server_default=func.now(), **kw)


def _vector_index(name: str) -> Index:
    return Index(
        name,
        "embedding",
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    token_version: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    settings: Mapped[dict] = mapped_column(JSONB, server_default="{}", default=dict)
    insights_stale: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    created_at: Mapped[datetime] = _now()


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    family: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_user_created", "user_id", "created_at"),
        Index("ix_documents_user_hash", "user_id", "content_hash"),
        Index("ix_documents_series", "series_id"),
        CheckConstraint("status IN ('queued','processing','ready','failed')", name="status"),
    )
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    series_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    title: Mapped[str] = mapped_column(String(300))
    filename: Mapped[str] = mapped_column(String(300))
    file_type: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list, server_default="{}")
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    content = deferred(mapped_column(LargeBinary, nullable=False))
    created_at: Mapped[datetime] = _now()
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    label: Mapped[str] = mapped_column(String(200))
    keywords: Mapped[list[str]] = mapped_column(ARRAY(String(200)))
    chunk_count: Mapped[int] = mapped_column(Integer)
    document_count: Mapped[int] = mapped_column(Integer)
    cohesion: Mapped[float] = mapped_column(Float)
    centroid = mapped_column(Vector(EMBEDDING_DIM))


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        _vector_index("ix_chunks_embedding"),
    )
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    document_id: Mapped[uuid.UUID] = _fk("documents.id", index=True)
    topic_id: Mapped[uuid.UUID | None] = _fk(
        "topics.id", ondelete="SET NULL", nullable=True, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    heading: Mapped[str | None] = mapped_column(String(500))
    page: Mapped[int | None] = mapped_column(Integer)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    word_count: Mapped[int] = mapped_column(Integer)
    # Passages that look like instructions to an AI: searchable, but never sent to an LLM.
    flagged: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Copied from the document so that searches do not need a join to skip old versions.
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    tsv = deferred(
        mapped_column(
            TSVECTOR,
            Computed(
                "to_tsvector('english', coalesce(heading, '') || ' ' || text)", persisted=True
            ),
        )
    )


memory_entities = Table(
    "memory_entities",
    Base.metadata,
    Column("memory_id", ForeignKey("memories.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "entity_id", ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True, index=True
    ),
)


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (
        Index("ix_memories_tsv", "tsv", postgresql_using="gin"),
        Index("ix_memories_user_created", "user_id", "created_at"),
        _vector_index("ix_memories_embedding"),
        CheckConstraint("status IN ('active','outdated')", name="status"),
    )
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    kind: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    status_reason: Mapped[str | None] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(20))  # document | conversation | manual
    salience: Mapped[float] = mapped_column(Float, default=0.5)
    importance: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    event_date: Mapped[str | None] = mapped_column(String(80))
    access_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    tsv = deferred(
        mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))
    )
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now(onupdate=func.now())

    evidence: Mapped[list[MemoryEvidence]] = relationship(
        back_populates="memory", cascade="all, delete-orphan", passive_deletes=True
    )
    entities: Mapped[list[Entity]] = relationship(secondary=memory_entities)


class MemoryEvidence(Base):
    __tablename__ = "memory_evidence"
    __table_args__ = (UniqueConstraint("memory_id", "chunk_id", "excerpt_hash"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    memory_id: Mapped[uuid.UUID] = _fk("memories.id", index=True)
    document_id: Mapped[uuid.UUID | None] = _fk("documents.id", nullable=True, index=True)
    chunk_id: Mapped[uuid.UUID | None] = _fk("chunks.id", nullable=True, index=True)
    message_id: Mapped[uuid.UUID | None] = _fk("messages.id", nullable=True, index=True)
    excerpt: Mapped[str] = mapped_column(Text)
    excerpt_hash: Mapped[str] = mapped_column(String(64))
    score: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = _now()
    memory: Mapped[Memory] = relationship(back_populates="evidence")


class Contradiction(Base):
    __tablename__ = "contradictions"
    __table_args__ = (
        UniqueConstraint("memory_a_id", "memory_b_id"),
        CheckConstraint("status IN ('open','resolved','dismissed')", name="status"),
    )
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    memory_a_id: Mapped[uuid.UUID] = _fk("memories.id", index=True)
    memory_b_id: Mapped[uuid.UUID] = _fk("memories.id", index=True)
    score: Mapped[float] = mapped_column(Float)
    explanation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    resolution: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = _now()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    memory_a: Mapped[Memory] = relationship(foreign_keys=[memory_a_id])
    memory_b: Mapped[Memory] = relationship(foreign_keys=[memory_b_id])


class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (UniqueConstraint("user_id", "norm"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    name: Mapped[str] = mapped_column(String(200))
    norm: Mapped[str] = mapped_column(String(200))
    type: Mapped[str] = mapped_column(String(20))
    score: Mapped[float] = mapped_column(Float, default=0.0)
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    created_at: Mapped[datetime] = _now()


class EntityMention(Base):
    __tablename__ = "entity_mentions"
    entity_id: Mapped[uuid.UUID] = _fk("entities.id", primary_key=True)
    chunk_id: Mapped[uuid.UUID] = _fk("chunks.id", primary_key=True, index=True)
    document_id: Mapped[uuid.UUID] = _fk("documents.id", index=True)
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    count: Mapped[int] = mapped_column(Integer)


class Relation(Base):
    __tablename__ = "relations"
    __table_args__ = (UniqueConstraint("source_id", "target_id", "type"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    source_id: Mapped[uuid.UUID] = _fk("entities.id", index=True)
    target_id: Mapped[uuid.UUID] = _fk("entities.id", index=True)
    type: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[float] = mapped_column(Float)


class RelationEvidence(Base):
    __tablename__ = "relation_evidence"
    __table_args__ = (UniqueConstraint("relation_id", "chunk_id"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    relation_id: Mapped[uuid.UUID] = _fk("relations.id", index=True)
    chunk_id: Mapped[uuid.UUID] = _fk("chunks.id", index=True)
    document_id: Mapped[uuid.UUID] = _fk("documents.id", index=True)
    excerpt: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)


class DocumentLink(Base):
    __tablename__ = "document_links"
    __table_args__ = (UniqueConstraint("document_a_id", "document_b_id"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    document_a_id: Mapped[uuid.UUID] = _fk("documents.id", index=True)
    document_b_id: Mapped[uuid.UUID] = _fk("documents.id", index=True)
    score: Mapped[float] = mapped_column(Float)
    similarity: Mapped[float] = mapped_column(Float)
    surprise: Mapped[float] = mapped_column(Float)
    shared: Mapped[list[str]] = mapped_column(ARRAY(String(200)))
    excerpt_a: Mapped[str] = mapped_column(Text)
    excerpt_b: Mapped[str] = mapped_column(Text)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (_vector_index("ix_messages_embedding"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id", index=True)
    conversation_id: Mapped[uuid.UUID] = _fk("conversations.id", index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )


class RetrievalEvent(Base):
    __tablename__ = "retrieval_events"
    __table_args__ = (Index("ix_retrieval_events_user_created", "user_id", "created_at"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    source: Mapped[str] = mapped_column(String(20))  # search | assistant
    query: Mapped[str] = mapped_column(Text)
    result_count: Mapped[int] = mapped_column(Integer)
    top_score: Mapped[float | None] = mapped_column(Float)
    answered: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int] = mapped_column(Integer)
    timings: Mapped[dict] = mapped_column(JSONB, default=dict)
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    created_at: Mapped[datetime] = _now()


class Activity(Base):
    __tablename__ = "activity"
    __table_args__ = (Index("ix_activity_user_created", "user_id", "created_at"),)
    id: Mapped[uuid.UUID] = _id()
    user_id: Mapped[uuid.UUID] = _fk("users.id")
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = _now()
