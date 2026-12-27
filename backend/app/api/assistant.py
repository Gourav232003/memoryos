from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, select

from app.assistant import engine
from app.auth.deps import CurrentUser, Db
from app.core.cache import rate_limit
from app.core.errors import AppError, NotFound
from app.core.logging import get_logger
from app.db.models import Conversation, Message
from app.memory.engine import delete_orphans

router = APIRouter(tags=["assistant"])
log = get_logger(__name__)


class AskIn(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=2000)
    ]
    conversation_id: uuid.UUID | None = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: str
    content: str
    sources: list
    meta: dict
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class RenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


def _own(db, user, conversation_id: uuid.UUID) -> Conversation:
    row = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
    if row is None:
        raise NotFound("Conversation not found")
    return row


@router.post("/assistant/ask")
def ask(body: AskIn, user: CurrentUser, db: Db) -> StreamingResponse:
    """Server-sent events: `conversation`, `status`, `sources`, `answer`, `error`."""
    rate_limit(f"ask:{user.id}", 30)
    if body.conversation_id:
        _own(db, user, body.conversation_id)
    user_id = user.id
    db.rollback()  # hand the connection back: the stream opens its own session

    def stream() -> Iterator[str]:
        try:
            for event in engine.ask(user_id, body.question, body.conversation_id):
                yield f"data: {json.dumps(event)}\n\n"
        except AppError as exc:
            yield f"data: {json.dumps({'type': 'error', 'detail': exc.message})}\n\n"
        except Exception:
            log.exception("assistant_failed")
            detail = "Something went wrong while answering. Try again."
            yield f"data: {json.dumps({'type': 'error', 'detail': detail})}\n\n"

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@router.get("/conversations")
def list_conversations(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ConversationOut]:
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
    )
    return [ConversationOut.model_validate(c) for c in rows]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: Db) -> ConversationDetail:
    row = _own(db, user, conversation_id)
    messages = db.scalars(
        select(Message).where(Message.conversation_id == row.id).order_by(Message.created_at)
    )
    return ConversationDetail(
        **ConversationOut.model_validate(row).model_dump(),
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: uuid.UUID, body: RenameIn, user: CurrentUser, db: Db
) -> ConversationOut:
    row = _own(db, user, conversation_id)
    row.title = body.title.strip()
    db.commit()
    return ConversationOut.model_validate(row)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    """Also forgets memories that came only from this conversation."""
    row = _own(db, user, conversation_id)
    db.execute(delete(Conversation).where(Conversation.id == row.id))
    delete_orphans(db, user.id)
    db.commit()
