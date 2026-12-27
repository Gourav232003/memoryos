from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.auth import service
from app.auth.deps import CurrentUser, Db, client_ip
from app.auth.security import create_access_token
from app.core.cache import rate_limit
from app.core.config import get_settings
from app.core.errors import Unauthorised
from app.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "memoryos_refresh"
COOKIE_PATH = "/api/v1/auth"
Password = Annotated[str, Field(min_length=10, max_length=200)]


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: Password


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    name: str
    created_at: datetime


class SessionOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: UserOut


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: Password


class DeleteIn(BaseModel):
    password: str = Field(max_length=200)


def _session(response: Response, user: User, refresh: str) -> SessionOut:
    settings = get_settings()
    response.set_cookie(
        COOKIE,
        refresh,
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
        path=COOKIE_PATH,
    )
    token, ttl = create_access_token(user.id, user.token_version)
    return SessionOut(access_token=token, expires_in=ttl, user=UserOut.model_validate(user))


def _limit(request: Request, email: str | None = None) -> None:
    limit = get_settings().auth_rate_limit
    rate_limit(f"auth:ip:{client_ip(request)}", limit * 3)
    if email:
        rate_limit(f"auth:account:{email.lower()}", limit)


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Db) -> SessionOut:
    _limit(request)
    user = service.register(db, body.email, body.name, body.password)
    return _session(response, user, service.issue_refresh(db, user.id))


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Db) -> SessionOut:
    _limit(request, body.email)
    user = service.authenticate(db, body.email, body.password)
    return _session(response, user, service.issue_refresh(db, user.id))


@router.post("/refresh")
def refresh(
    response: Response, db: Db, token: Annotated[str | None, Cookie(alias=COOKIE)] = None
) -> SessionOut:
    if not token:
        raise Unauthorised("Sign in to continue")
    user, new_token = service.rotate_refresh(db, token)
    return _session(response, user, new_token)


@router.post("/logout", status_code=204)
def logout(
    response: Response, db: Db, token: Annotated[str | None, Cookie(alias=COOKIE)] = None
) -> None:
    service.logout(db, token)
    response.delete_cookie(COOKIE, path=COOKIE_PATH)


@router.get("/me")
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me")
def update_me(body: ProfileIn, user: CurrentUser, db: Db) -> UserOut:
    user.name = body.name.strip()
    db.commit()
    return UserOut.model_validate(user)


@router.post("/password")
def change_password(
    body: PasswordIn, request: Request, response: Response, user: CurrentUser, db: Db
) -> SessionOut:
    _limit(request, user.email)
    service.change_password(db, user, body.current_password, body.new_password)
    return _session(response, user, service.issue_refresh(db, user.id))


@router.delete("/me", status_code=204)
def delete_me(
    body: DeleteIn, request: Request, response: Response, user: CurrentUser, db: Db
) -> None:
    _limit(request, user.email)
    service.delete_account(db, user, body.password)
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
