from __future__ import annotations

import json

from fastapi import APIRouter, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from app.auth.deps import CurrentUser, Db
from app.core.errors import AppError
from app.llm import providers
from app.services.export import export

router = APIRouter(prefix="/settings", tags=["settings"])


class ProviderOut(BaseModel):
    name: str
    label: str
    external: bool


class SettingsOut(BaseModel):
    llm_provider: str
    remember_conversations: bool
    providers: list[ProviderOut]


class SettingsPatch(BaseModel):
    llm_provider: str | None = None
    remember_conversations: bool | None = None


def _present(user) -> SettingsOut:
    return SettingsOut(
        llm_provider=providers.resolve(user.settings.get("llm_provider")),
        remember_conversations=user.settings.get("remember_conversations", True),
        providers=[
            ProviderOut(name=n, label=providers.label(n), external=n in {"anthropic", "openai"})
            for n in providers.available()
        ],
    )


@router.get("")
def get_settings(user: CurrentUser) -> SettingsOut:
    return _present(user)


@router.patch("")
def update_settings(body: SettingsPatch, user: CurrentUser, db: Db) -> SettingsOut:
    changes = body.model_dump(exclude_none=True)
    if "llm_provider" in changes and changes["llm_provider"] not in providers.available():
        raise AppError("That answer model is not configured on this server")
    user.settings = {**user.settings, **changes}
    db.commit()
    return _present(user)


@router.get("/export")
def export_data(user: CurrentUser, db: Db) -> Response:
    return Response(
        json.dumps(jsonable_encoder(export(db, user)), indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="memoryos-export.json"'},
    )
