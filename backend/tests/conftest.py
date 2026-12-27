"""Tests run against a real PostgreSQL with pgvector and the real pretrained models."""

import os
import uuid

os.environ["ENVIRONMENT"] = "test"
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-1234"
os.environ["DATABASE_URL"] = os.getenv(
    "TEST_DATABASE_URL", "postgresql+psycopg://memoryos:memoryos@localhost:5432/memoryos_test"
)
os.environ["JOB_BACKEND"] = "inline"
os.environ["REDIS_URL"] = ""
os.environ["LLM_PROVIDER"] = "extractive"
os.environ["AUTH_RATE_LIMIT"] = "1000"
for key in ("LOCAL_LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
    os.environ[key] = ""

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.session import get_engine
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def database():
    with get_engine().begin() as conn:
        assert conn.engine.url.database.startswith("memoryos_test")
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    root = os.path.dirname(os.path.dirname(__file__))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    command.upgrade(cfg, "head")
    yield


class Account:
    """A signed-in user with its own cookie jar."""

    def __init__(self):
        self.http = TestClient(app, raise_server_exceptions=False)
        self.email = f"{uuid.uuid4().hex[:12]}@example.com"
        self.password = "correct horse battery"
        r = self.http.post(
            "/api/v1/auth/register",
            json={"email": self.email, "name": "Test", "password": self.password},
        )
        assert r.status_code == 201, r.text
        self.use(r.json()["access_token"])
        self.id = r.json()["user"]["id"]

    def use(self, token):
        self.token = token
        self.http.headers["Authorization"] = f"Bearer {token}"

    def __getattr__(self, verb):
        method = getattr(self.http, verb)
        return lambda path, **kw: method(f"/api/v1{path}", **kw)

    def upload(self, name: str, data: bytes | str, **form):
        body = data.encode() if isinstance(data, str) else data
        return self.post("/documents", files={"file": (name, body)}, data=form)


@pytest.fixture
def account():
    return Account()


@pytest.fixture
def other_account():
    return Account()


@pytest.fixture
def anonymous():
    return TestClient(app, raise_server_exceptions=False)
