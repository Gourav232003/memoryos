"""Full export of a user's data as JSON."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Conversation, Document, Entity, Memory, Message, Relation, User


def export(db: Session, user: User) -> dict:
    names = {e.id: e for e in db.scalars(select(Entity).where(Entity.user_id == user.id)).all()}
    messages = db.scalars(
        select(Message).where(Message.user_id == user.id).order_by(Message.created_at)
    ).all()
    return {
        "exported_at": datetime.now(UTC),
        "account": {"email": user.email, "name": user.name, "created_at": user.created_at},
        "documents": [
            {
                "id": d.id, "title": d.title, "filename": d.filename, "version": d.version,
                "tags": d.tags, "summary": d.summary, "created_at": d.created_at,
            }
            for d in db.scalars(
                select(Document).where(Document.user_id == user.id).order_by(Document.created_at)
            )
        ],
        "memories": [
            {
                "content": m.content, "kind": m.kind, "status": m.status, "origin": m.origin,
                "importance": m.importance, "confidence": m.confidence,
                "created_at": m.created_at, "evidence": [e.excerpt for e in m.evidence],
            }
            for m in db.scalars(
                select(Memory)
                .options(selectinload(Memory.evidence))
                .where(Memory.user_id == user.id)
                .order_by(Memory.created_at)
            )
        ],
        "entities": [{"name": e.name, "type": e.type} for e in names.values()],
        "relations": [
            {
                "source": names[r.source_id].name, "type": r.type,
                "target": names[r.target_id].name, "confidence": r.confidence,
            }
            for r in db.scalars(select(Relation).where(Relation.user_id == user.id))
        ],
        "conversations": [
            {
                "title": c.title, "created_at": c.created_at,
                "messages": [
                    {"role": m.role, "content": m.content, "at": m.created_at}
                    for m in messages if m.conversation_id == c.id
                ],
            }
            for c in db.scalars(select(Conversation).where(Conversation.user_id == user.id))
        ],
    }  # fmt: skip
