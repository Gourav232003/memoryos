from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.auth.deps import CurrentUser, Db
from app.core.config import get_settings
from app.services import documents as service

router = APIRouter(prefix="/documents", tags=["documents"])
FileType = Literal["pdf", "docx", "txt", "md", "csv"]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    filename: str
    file_type: str
    size_bytes: int
    version: int
    is_current: bool
    tags: list[str]
    meta: dict
    status: str
    error: str | None
    summary: str | None
    word_count: int
    chunk_count: int
    created_at: datetime
    processed_at: datetime | None


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    total: int
    tags: list[str]


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    ordinal: int
    text: str
    heading: str | None
    page: int | None
    flagged: bool


class RelatedOut(BaseModel):
    document_id: uuid.UUID
    title: str
    score: float
    surprise: float
    shared: list[str]
    excerpt: str
    their_excerpt: str


class NoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=500_000)
    tags: list[str] = Field(default=[], max_length=20)


class DocumentPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    tags: list[str] | None = Field(None, max_length=20)


@router.post("", status_code=202)
def upload(
    user: CurrentUser,
    db: Db,
    file: Annotated[UploadFile, File()],
    tags: Annotated[str, Form(description="Comma-separated")] = "",
) -> DocumentOut:
    # One byte over the limit is enough to know it is too large.
    data = file.file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    doc = service.add(db, user.id, file.filename or "", data, tags.split(","))
    return DocumentOut.model_validate(doc)


@router.post("/note", status_code=202)
def create_note(body: NoteIn, user: CurrentUser, db: Db) -> DocumentOut:
    return DocumentOut.model_validate(
        service.add_note(db, user.id, body.title, body.text, body.tags)
    )


@router.get("")
def list_documents(
    user: CurrentUser,
    db: Db,
    q: Annotated[str | None, Query(max_length=200)] = None,
    file_type: FileType | None = None,
    tag: str | None = None,
    status: Literal["queued", "processing", "ready", "failed"] | None = None,
    sort: Literal["newest", "oldest", "title", "size"] = "newest",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentPage:
    page = service.search_library(db, user.id, q, file_type, tag, status, sort, limit, offset)
    return DocumentPage(
        items=[DocumentOut.model_validate(d) for d in page.items],
        total=page.total,
        tags=service.all_tags(db, user.id),
    )


@router.get("/{document_id}")
def get_document(document_id: uuid.UUID, user: CurrentUser, db: Db) -> DocumentOut:
    return DocumentOut.model_validate(service.get(db, user.id, document_id))


@router.patch("/{document_id}")
def update_document(
    document_id: uuid.UUID, body: DocumentPatch, user: CurrentUser, db: Db
) -> DocumentOut:
    doc = service.get(db, user.id, document_id)
    return DocumentOut.model_validate(service.update_details(db, doc, body.title, body.tags))


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.remove(db, service.get(db, user.id, document_id))


@router.get("/{document_id}/chunks")
def get_chunks(document_id: uuid.UUID, user: CurrentUser, db: Db) -> list[ChunkOut]:
    doc = service.get(db, user.id, document_id)
    return [ChunkOut.model_validate(c) for c in service.chunks(db, doc)]


@router.get("/{document_id}/versions")
def get_versions(document_id: uuid.UUID, user: CurrentUser, db: Db) -> list[DocumentOut]:
    doc = service.get(db, user.id, document_id)
    return [DocumentOut.model_validate(d) for d in service.versions(db, doc)]


@router.get("/{document_id}/related")
def get_related(document_id: uuid.UUID, user: CurrentUser, db: Db) -> list[RelatedOut]:
    doc = service.get(db, user.id, document_id)
    out = []
    for link, other in service.related(db, doc):
        mine_first = link.document_a_id == doc.id
        out.append(
            RelatedOut(
                document_id=other.id,
                title=other.title,
                score=link.score,
                surprise=link.surprise,
                shared=link.shared,
                excerpt=link.excerpt_a if mine_first else link.excerpt_b,
                their_excerpt=link.excerpt_b if mine_first else link.excerpt_a,
            )
        )
    return out


@router.get("/{document_id}/file")
def download(document_id: uuid.UUID, user: CurrentUser, db: Db) -> Response:
    doc = service.get(db, user.id, document_id)
    # Always an attachment of an opaque type, so a browser never renders uploaded content.
    return Response(
        doc.content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}"},
    )


@router.post("/{document_id}/reprocess", status_code=202)
def reprocess(document_id: uuid.UUID, user: CurrentUser, db: Db) -> DocumentOut:
    doc = service.get(db, user.id, document_id)
    return DocumentOut.model_validate(service.reprocess(db, doc))
