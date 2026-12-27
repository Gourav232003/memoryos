from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Unauthorised
from app.db.models import User
from app.db.session import get_db

from .security import decode_access_token

_bearer = HTTPBearer(auto_error=False)
Db = Annotated[Session, Depends(get_db)]


def current_user(
    db: Db, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    if credentials is None:
        raise Unauthorised("Sign in to continue")
    user_id, version = decode_access_token(credentials.credentials)
    user = db.get(User, user_id)
    if user is None or user.token_version != version:
        raise Unauthorised("Your session has expired. Sign in again.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy:
        # The last entry was added by the trusted proxy; earlier ones can be forged.
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"
