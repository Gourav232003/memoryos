"""Environment-based configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EMBEDDING_DIM = 384


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://memoryos:memoryos@localhost:5432/memoryos"
    redis_url: str | None = None
    job_backend: Literal["inline", "thread", "rq"] = "thread"

    jwt_secret: SecretStr
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cors_origins: str = ""
    trust_proxy: bool = False
    auth_rate_limit: int = Field(10, description="Attempts per minute")

    max_upload_mb: int = 20
    max_pdf_pages: int = 1500
    max_text_chars: int = 3_000_000

    llm_provider: Literal["extractive", "local", "anthropic", "openai"] = "extractive"
    llm_max_tokens: int = 8000
    llm_timeout_seconds: float = 90
    local_llm_model: str | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_unset(cls, value, info):
        if value == "" and info.field_name not in {"cors_origins", "jwt_secret"}:
            return cls.model_fields[info.field_name].default
        return value

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, url: str) -> str:
        # Hosting platforms hand out postgres:// URLs.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @model_validator(mode="after")
    def _check(self):
        secret = self.jwt_secret.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if self.job_backend == "rq" and not self.redis_url:
            raise ValueError("JOB_BACKEND=rq needs REDIS_URL")
        if self.anthropic_api_key and not self.anthropic_model:
            raise ValueError("ANTHROPIC_API_KEY needs ANTHROPIC_MODEL")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
