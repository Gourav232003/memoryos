from typing import Annotated

from fastapi import APIRouter, Query

from app.auth.deps import CurrentUser, Db
from app.services import dashboard as service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(user: CurrentUser, db: Db, days: Annotated[int, Query(ge=7, le=365)] = 30) -> dict:
    return service.summary(db, user.id, days)
