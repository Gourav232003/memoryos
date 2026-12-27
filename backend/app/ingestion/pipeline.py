"""Document processing: extract, chunk, embed, and merge into memory and graph."""

from __future__ import annotations

import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime

import numpy as np
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core.errors import AppError, InvalidFile
from app.core.logging import get_logger
from app.db.models import Activity, Chunk, Document, EntityMention, RelationEvidence, User
from app.db.session import session_scope
from app.graph import engine as graph
from app.memory import engine as memory
from memoryos_ml.chunking import chunk_text, in_context
from memoryos_ml.entities import ExtractedEntity, acronyms, extract_entities
from memoryos_ml.memories import extract_memories
from memoryos_ml.models import get_models
from memoryos_ml.relations import extract_relations

from .extract import extract
from .safety import looks_like_injection

log = get_logger(__name__)
NEAR_DUPLICATE = 0.97


def lock_user(db: Session, user_id: uuid.UUID) -> None:
    """Serialise writes to one user's memory and graph until the transaction ends."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"mem:{user_id}"}
    )


def process_document(document_id: uuid.UUID) -> bool:
    """Process one queued document. Safe to run again: a rerun replaces earlier output."""
    started = time.perf_counter()
    with session_scope() as db:
        claimed = db.execute(
            update(Document)
            .where(Document.id == document_id, Document.status.in_(("queued", "processing")))
            .values(status="processing", error=None)
            .returning(Document.id)
        ).scalar()
    if claimed is None:
        return False
    try:
        with session_scope() as db:
            stats = _process(db, document_id)
        log.info(
            "document_processed",
            document_id=str(document_id),
            ms=round((time.perf_counter() - started) * 1000),
            **stats,
        )
        return True
    except Exception as exc:
        if not isinstance(exc, AppError):
            log.exception("document_failed", document_id=str(document_id))
        message = exc.message if isinstance(exc, AppError) else "Processing failed unexpectedly"
        with session_scope() as db:
            db.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(status="failed", error=message)
            )
        return False


def _process(db: Session, document_id: uuid.UUID) -> dict:
    models = get_models()
    doc = db.get(Document, document_id)
    if doc is None:
        raise InvalidFile("The document was deleted")
    extracted = extract(doc.file_type, doc.content)
    pieces = chunk_text(extracted.text, extracted.pages)
    if not pieces:
        raise InvalidFile("The file contains no text")
    if extracted.title and not doc.meta.get("title_set_by_user"):
        doc.title = extracted.title

    # A passage rarely repeats what its document is about, so it is embedded with its context.
    vectors = models.embed([in_context(doc.title, p.heading, p.text) for p in pieces])
    flags = [looks_like_injection(f"{p.heading or ''}\n{p.text}") for p in pieces]
    nlp = models.nlp()
    parsed = [
        nlp("") if flagged else d
        for d, flagged in zip(
            nlp.pipe((re.sub(r"\s+", " ", p.text) for p in pieces), batch_size=32),
            flags,
            strict=True,
        )
    ]
    headings = [None if f else p.heading for p, f in zip(pieces, flags, strict=True)]
    entities = extract_entities(parsed, headings)
    names = models.embed([e.name for e in entities])
    relations = extract_relations(
        parsed,
        {e.norm for e in entities},
        dict(zip((e.norm for e in entities), names, strict=True)),
    )
    aliases = acronyms(extracted.text)
    entities = _apply_aliases(entities, aliases)
    known = {e.norm: e.score for e in entities}
    candidates = [] if doc.file_type == "csv" else extract_memories(parsed, known, models.embed)

    # Database work starts here, so the lock is held only while merging.
    lock_user(db, doc.user_id)
    db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
    superseded = db.scalars(
        select(Document.id).where(
            Document.series_id == doc.series_id,
            Document.id != doc.id,
            Document.version < doc.version,
            Document.is_current,
        )
    ).all()
    if superseded:
        db.execute(update(Document).where(Document.id.in_(superseded)).values(is_current=False))
        db.execute(update(Chunk).where(Chunk.document_id.in_(superseded)).values(active=False))
        # The graph describes current knowledge only.
        for table in (EntityMention, RelationEvidence):
            db.execute(delete(table).where(table.document_id.in_(superseded)))
    doc.is_current = True

    chunk_ids = [uuid.uuid4() for _ in pieces]
    db.add_all(
        Chunk(
            id=cid,
            user_id=doc.user_id,
            document_id=doc.id,
            ordinal=i,
            text=p.text,
            heading=(p.heading or "")[:500] or None,
            page=p.page,
            start_char=p.start,
            end_char=p.end,
            word_count=p.words,
            flagged=flags[i],
            active=True,
            embedding=vectors[i],
        )
        for i, (cid, p) in enumerate(zip(chunk_ids, pieces, strict=True))
    )
    db.flush()

    ids = graph.upsert_entities(db, doc.user_id, entities)
    graph.add_mentions(db, doc.user_id, doc.id, chunk_ids, entities, ids)
    aliased = {**ids, **{a: ids[full] for a, full in aliases.items() if full in ids}}
    graph.add_relations(db, doc.user_id, doc.id, chunk_ids, relations, aliased)

    created = memory.consolidate(
        db,
        doc.user_id,
        [
            memory.NewMemory(
                text=c.text,
                kind=c.kind,
                salience=c.salience,
                embedding=c.embedding,
                origin="document",
                entity_ids=[aliased[n] for n in c.entities if n in aliased],
                document_id=doc.id,
                chunk_id=chunk_ids[c.chunk],
                event_date=c.event_date,
            )
            for c in candidates
        ],
    )
    if superseded:
        memory.retire_unsupported(
            db, doc.user_id, f"No longer stated in version {doc.version} of {doc.title}"[:300]
        )
    memory.delete_orphans(db, doc.user_id)
    graph.refresh_relations(db, doc.user_id)

    centre = vectors.mean(axis=0)
    doc.embedding = centre / (np.linalg.norm(centre) + 1e-9)
    doc.word_count = sum(len(p.text.split()) for p in pieces)
    doc.chunk_count = len(pieces)
    lead = sorted(sorted(candidates, key=lambda c: -c.salience)[:3], key=lambda c: c.chunk)
    doc.summary = " ".join(c.text for c in lead) or pieces[0].text[:400]
    kept = {k: v for k, v in doc.meta.items() if k == "title_set_by_user"}
    doc.meta = {
        **extracted.meta,
        **kept,
        "flagged_passages": sum(flags),
        "near_duplicate_of": _near_duplicate(db, doc),
    }
    doc.status = "ready"
    doc.processed_at = datetime.now(UTC)
    db.execute(update(User).where(User.id == doc.user_id).values(insights_stale=True))
    db.add(
        Activity(
            user_id=doc.user_id,
            kind="document_updated" if doc.version > 1 else "document_added",
            title=doc.title,
            ref_id=doc.id,
        )
    )
    return {"chunks": len(pieces), "entities": len(entities), "memories": len(created)}


def _apply_aliases(
    entities: list[ExtractedEntity], aliases: dict[str, str]
) -> list[ExtractedEntity]:
    """Fold "SVM" into "Support Vector Machine" when the document spells it out."""
    by_norm = {e.norm: e for e in entities}
    for short, full in aliases.items():
        if short in by_norm and full in by_norm and short != full:
            alias, target = by_norm.pop(short), by_norm[full]
            target.count += alias.count
            target.chunk_counts = Counter(target.chunk_counts) + Counter(alias.chunk_counts)
            target.score = max(target.score, alias.score)
    return list(by_norm.values())


def _near_duplicate(db: Session, doc: Document) -> dict | None:
    distance = Document.embedding.cosine_distance(doc.embedding)
    row = db.execute(
        select(Document.id, Document.title, 1 - distance)
        .where(
            Document.user_id == doc.user_id,
            Document.series_id != doc.series_id,
            Document.is_current,
            Document.status == "ready",
        )
        .order_by(distance)
        .limit(1)
    ).first()
    if row and row[2] >= NEAR_DUPLICATE:
        return {"id": str(row[0]), "title": row[1], "similarity": round(float(row[2]), 3)}
    return None
