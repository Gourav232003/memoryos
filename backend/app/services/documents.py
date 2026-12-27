"""Document library: uploads, versions, notes, metadata and deletion."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import PurePath

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.orm import Session

from app import jobs
from app.core.errors import Conflict, InvalidFile, NotFound
from app.db.models import Activity, Chunk, Document, DocumentLink, User
from app.graph import engine as graph
from app.ingestion.pipeline import lock_user
from app.ingestion.validation import clean_filename, validate_upload
from app.memory import engine as memory

# The newest version of each series is listed, plus uploads still being processed.
_LISTED = or_(Document.is_current, Document.status != "ready")


def get(db: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.user_id == user_id))
    if doc is None:
        raise NotFound("Document not found")
    return doc


def clean_tags(tags: list[str]) -> list[str]:
    seen = {t.strip().lower()[:60]: None for t in tags if t.strip()}
    return list(seen)[:20]


def add(
    db: Session,
    user_id: uuid.UUID,
    filename: str,
    data: bytes,
    tags: list[str] | None = None,
    title: str | None = None,
) -> Document:
    """Validate, detect duplicates and versions, store and queue."""
    filename = clean_filename(filename)
    if not filename:
        raise InvalidFile("The file needs a name")
    file_type = validate_upload(filename, data)
    digest = hashlib.sha256(data).hexdigest()

    lock_user(db, user_id)  # two identical uploads at once must not both pass the check
    twin = db.scalar(
        select(Document)
        .where(
            Document.user_id == user_id,
            Document.content_hash == digest,
            Document.status != "failed",
            _LISTED,
        )
        .limit(1)
    )
    if twin:
        db.rollback()
        raise Conflict(f"You already have this document: {twin.title}", document_id=str(twin.id))
    previous = db.scalar(
        select(Document)
        .where(Document.user_id == user_id, func.lower(Document.filename) == filename.lower())
        .order_by(Document.version.desc())
        .limit(1)
    )
    title = (title or "").strip()[:300]
    doc = Document(
        id=uuid.uuid4(),
        user_id=user_id,
        series_id=previous.series_id if previous else uuid.uuid4(),
        version=previous.version + 1 if previous else 1,
        is_current=previous is None,  # a new version takes over once it is processed
        title=title or PurePath(filename).stem.replace("_", " ").strip() or filename,
        filename=filename,
        file_type=file_type,
        size_bytes=len(data),
        content_hash=digest,
        tags=clean_tags(tags or (previous.tags if previous else [])),
        meta={"title_set_by_user": True} if title else {},
        content=data,
        status="queued",
    )
    db.add(doc)
    db.commit()
    jobs.enqueue_document(doc.id)
    db.refresh(doc)
    return doc


def add_note(db: Session, user_id: uuid.UUID, title: str, text: str, tags: list[str]) -> Document:
    name = clean_filename(title)[:120].strip(". ") or "Note"
    return add(db, user_id, f"{name}.md", text.encode(), tags, title)


@dataclass
class Page:
    items: list
    total: int


def search_library(
    db: Session,
    user_id: uuid.UUID,
    q: str | None = None,
    file_type: str | None = None,
    tag: str | None = None,
    status: str | None = None,
    sort: str = "newest",
    limit: int = 30,
    offset: int = 0,
) -> Page:
    where = [Document.user_id == user_id, _LISTED]
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(or_(Document.title.ilike(pattern), Document.filename.ilike(pattern)))
    if file_type:
        where.append(Document.file_type == file_type)
    if tag:
        where.append(Document.tags.any(tag))  # type: ignore[arg-type]
    if status:
        where.append(Document.status == status)
    order = {
        "newest": Document.created_at.desc(),
        "oldest": Document.created_at.asc(),
        "title": func.lower(Document.title).asc(),
        "size": Document.size_bytes.desc(),
    }[sort]
    total = db.scalar(select(func.count()).select_from(Document).where(*where)) or 0
    rows = db.scalars(
        select(Document).where(*where).order_by(order, Document.id).limit(limit).offset(offset)
    ).all()
    return Page(list(rows), total)


def all_tags(db: Session, user_id: uuid.UUID) -> list[str]:
    tag = func.unnest(Document.tags).label("tag")
    return list(
        db.scalars(select(tag).where(Document.user_id == user_id, _LISTED).distinct().order_by(tag))
    )


def update_details(
    db: Session, doc: Document, title: str | None, tags: list[str] | None
) -> Document:
    if title is not None:
        doc.title = title.strip()[:300]
        doc.meta = {**doc.meta, "title_set_by_user": True}
    if tags is not None:
        doc.tags = clean_tags(tags)
    db.commit()
    return doc


def versions(db: Session, doc: Document) -> list[Document]:
    return list(
        db.scalars(
            select(Document)
            .where(Document.series_id == doc.series_id, Document.user_id == doc.user_id)
            .order_by(Document.version.desc())
        )
    )


def chunks(db: Session, doc: Document) -> list[Chunk]:
    return list(
        db.scalars(select(Chunk).where(Chunk.document_id == doc.id).order_by(Chunk.ordinal))
    )


def related(db: Session, doc: Document) -> list[tuple[DocumentLink, Document]]:
    other = case(
        (DocumentLink.document_a_id == doc.id, DocumentLink.document_b_id),
        else_=DocumentLink.document_a_id,
    )
    return list(
        db.execute(
            select(DocumentLink, Document)
            .join(Document, Document.id == other)
            .where(
                DocumentLink.user_id == doc.user_id,
                or_(DocumentLink.document_a_id == doc.id, DocumentLink.document_b_id == doc.id),
            )
            .order_by(DocumentLink.score.desc())
        ).all()
    )


def reprocess(db: Session, doc: Document) -> Document:
    if doc.status in {"queued", "processing"}:
        raise Conflict("This document is already being processed")
    doc.status, doc.error = "queued", None
    db.commit()
    jobs.enqueue_document(doc.id)
    db.refresh(doc)
    return doc


def remove(db: Session, doc: Document) -> None:
    """Delete a document with all its versions and everything derived only from it."""
    user_id, title = doc.user_id, doc.title
    lock_user(db, user_id)
    affected = memory_ids_for_series(db, doc)
    for version in versions(db, doc):
        db.delete(version)
    db.flush()
    db.expire_all()
    memory.delete_orphans(db, user_id)
    memory.retire_unsupported(db, user_id, f"Its source, {title}, was deleted"[:300])
    graph.refresh_relations(db, user_id)
    memory.rescore(db, user_id, affected)
    db.execute(update(User).where(User.id == user_id).values(insights_stale=True))
    db.add(Activity(user_id=user_id, kind="document_deleted", title=title))
    db.commit()
    jobs.enqueue_insights(user_id)


def memory_ids_for_series(db: Session, doc: Document) -> list[uuid.UUID]:
    from app.db.models import MemoryEvidence

    return list(
        db.scalars(
            select(MemoryEvidence.memory_id)
            .join(Document, Document.id == MemoryEvidence.document_id)
            .where(Document.series_id == doc.series_id)
            .distinct()
        )
    )
