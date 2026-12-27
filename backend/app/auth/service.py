"""Accounts, sign-in and refresh-token rotation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Unauthorised
from app.core.logging import get_logger
from app.db.models import RefreshToken, User

from .security import hash_password, hash_token, new_refresh_token, verify_password

log = get_logger(__name__)


def register(db: Session, email: str, name: str, password: str) -> User:
    user = User(email=email.lower(), name=name.strip(), password_hash=hash_password(password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("An account with this email already exists") from exc
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if not verify_password(password, user.password_hash if user else None) or user is None:
        raise Unauthorised("Email or password is incorrect")
    return user


def issue_refresh(db: Session, user_id: uuid.UUID, family: uuid.UUID | None = None) -> str:
    token, hashed = new_refresh_token()
    now = datetime.now(UTC)
    db.execute(
        delete(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.expires_at < now)
    )
    db.add(
        RefreshToken(
            user_id=user_id,
            family=family or uuid.uuid4(),
            token_hash=hashed,
            expires_at=now + timedelta(days=get_settings().refresh_token_days),
        )
    )
    db.commit()
    return token


def rotate_refresh(db: Session, token: str) -> tuple[User, str]:
    """Swap a refresh token for a new one.

    A token presented twice means it was copied, so its whole family is revoked. A short grace
    period covers two browser tabs refreshing at the same moment.
    """
    row = db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)).with_for_update()
    )
    now = datetime.now(UTC)
    if row is None or row.expires_at < now:
        raise Unauthorised("Your session has expired. Sign in again.")
    if row.revoked_at is not None:
        alive = db.scalar(
            select(RefreshToken.id).where(
                RefreshToken.family == row.family, RefreshToken.revoked_at.is_(None)
            )
        )
        if alive is None or now - row.revoked_at > timedelta(seconds=10):
            _revoke_family(db, row.family)
            db.commit()
            log.warning("refresh_token_reuse", user_id=str(row.user_id))
            raise Unauthorised("Your session has expired. Sign in again.")
    else:
        row.revoked_at = now
    user = db.get_one(User, row.user_id)
    return user, issue_refresh(db, user.id, row.family)


def logout(db: Session, token: str | None) -> None:
    if not token:
        return
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)))
    if row:
        _revoke_family(db, row.family)
        db.commit()


def change_password(db: Session, user: User, current: str, new: str) -> None:
    """Also signs out every other session."""
    if not verify_password(current, user.password_hash):
        raise Unauthorised("Current password is incorrect")
    user.password_hash = hash_password(new)
    user.token_version += 1
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    db.commit()


def delete_account(db: Session, user: User, password: str) -> None:
    if not verify_password(password, user.password_hash):
        raise Unauthorised("Password is incorrect")
    db.execute(delete(User).where(User.id == user.id))
    db.commit()


def _revoke_family(db: Session, family: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family == family, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
