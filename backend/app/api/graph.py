from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.auth.deps import CurrentUser, Db
from app.services import graph as service

router = APIRouter(prefix="/graph", tags=["graph"])
EntityType = Literal["concept", "person", "organisation", "place", "event", "work"]


@router.get("")
def get_graph(
    user: CurrentUser,
    db: Db,
    centre: uuid.UUID | None = None,
    depth: Annotated[int, Query(ge=1, le=3)] = 1,
    types: Annotated[list[EntityType] | None, Query()] = None,
    include_documents: bool = False,
    limit: Annotated[int, Query(ge=5, le=200)] = 80,
) -> dict:
    return service.subgraph(db, user.id, centre, depth, types, include_documents, limit)


@router.get("/entities")
def find_entities(
    user: CurrentUser, db: Db, q: Annotated[str, Query(min_length=1, max_length=100)]
) -> list[dict]:
    return service.find(db, user.id, q)


@router.get("/path")
def get_path(
    user: CurrentUser,
    db: Db,
    start: uuid.UUID,
    end: uuid.UUID,
) -> dict:
    return service.path(db, user.id, start, end)


@router.get("/entities/{entity_id}")
def get_entity(entity_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    return service.detail(db, user.id, entity_id)


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    service.remove_entity(db, user.id, entity_id)
