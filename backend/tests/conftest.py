"""Shared pytest fixtures.

Integration tests run against a dedicated ``rag_test`` database (created and
migrated automatically) in the project's PostgreSQL+pgvector container and
Redis DB 15. Embeddings and reranking use the real configured local models;
LLM calls are served by deterministic test doubles (see ``tests/llm_doubles.py``)
unless a test is marked ``live_llm``.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

# ---- Environment must be configured before importing the app ---------------
_TEST_DB = os.environ.get("TEST_DATABASE_NAME", "rag_test")
_PG = os.environ.get("TEST_PG_HOSTPORT", "localhost:5434")
_UPLOADS = Path(tempfile.mkdtemp(prefix="rag-test-uploads-"))
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": f"postgresql+asyncpg://rag:rag@{_PG}/{_TEST_DB}",
        "SYNC_DATABASE_URL": f"postgresql+psycopg://rag:rag@{_PG}/{_TEST_DB}",
        "REDIS_URL": os.environ.get("TEST_REDIS_URL", "redis://localhost:6380/15"),
        "CELERY_TASK_ALWAYS_EAGER": "true",
        "UPLOAD_DIR": str(_UPLOADS),
        "JWT_SECRET": "test-secret-" + "x" * 40,
        "RATE_LIMIT_PER_MINUTE": "100000",
        "RATE_LIMIT_CHAT_PER_MINUTE": "100000",
        "RATE_LIMIT_REGISTER_PER_HOUR": "100000",
        "RATE_LIMIT_LOGIN_PER_5MIN": "100000",
        "LOG_JSON": "false",
        "LOG_LEVEL": "WARNING",
        "CACHE_ENABLED": "true",
        "CHUNK_SIZE": "600",
        "PRELOAD_MODELS": "false",
        "CHUNK_OVERLAP": "80",
    }
)

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from alembic import command  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _services_available() -> bool:
    try:
        with psycopg.connect(f"postgresql://rag:rag@{_PG}/rag", connect_timeout=3):
            pass
        import redis

        redis.Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=2).ping()
        return True
    except Exception:
        return False


SERVICES_UP = _services_available()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    run_live = os.environ.get("RUN_LIVE_LLM_TESTS") == "1"
    for item in items:
        if "integration" in item.keywords and not SERVICES_UP:
            item.add_marker(
                pytest.mark.skip(reason="PostgreSQL/Redis not reachable (docker compose up -d postgres redis)")
            )
        if "live_llm" in item.keywords and not run_live:
            item.add_marker(pytest.mark.skip(reason="set RUN_LIVE_LLM_TESTS=1 to call a real LLM provider"))


@pytest.fixture(scope="session")
def migrated_db() -> None:
    if not SERVICES_UP:
        pytest.skip("services unavailable")
    with psycopg.connect(f"postgresql://rag:rag@{_PG}/rag", autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{_TEST_DB}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{_TEST_DB}"')
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")
    import redis

    redis.Redis.from_url(os.environ["REDIS_URL"]).flushdb()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_uploads() -> AsyncIterator[None]:
    yield
    shutil.rmtree(_UPLOADS, ignore_errors=True)


@pytest.fixture
def llm_double(monkeypatch: pytest.MonkeyPatch):
    """Route generator + verifier LLM calls to the deterministic extractive double."""
    from tests.llm_doubles import ExtractiveLLM

    llm = ExtractiveLLM()
    import app.services.container as container

    monkeypatch.setattr(container, "get_generator_llm", lambda: llm)
    monkeypatch.setattr(container, "get_verifier_llm", lambda: llm)
    return llm


@pytest.fixture
async def client(migrated_db: None) -> AsyncIterator[AsyncClient]:
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=300) as ac:
        yield ac


async def register(client: AsyncClient, email: str | None = None) -> dict:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    r = await client.post(
        "/api/v1/auth/register", json={"email": email, "password": "Str0ng!Passw0rd", "full_name": "T"}
    )
    assert r.status_code == 201, r.text
    token = r.json()["access_token"]
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    ws = me.json()["workspaces"][0]["id"]
    return {
        "email": email,
        "token": token,
        "workspace_id": ws,
        "headers": {"Authorization": f"Bearer {token}", "X-Workspace-ID": ws},
        "user": me.json()["user"],
    }


@pytest.fixture
async def user(client: AsyncClient) -> dict:
    return await register(client)


@pytest.fixture(autouse=True)
def _block_real_llm_calls(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Safety net: outside ``live_llm`` tests, building a real provider client is an error (no surprise API bills)."""
    if "live_llm" in request.keywords:
        return
    import app.generation.llm_factory as factory

    def _refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Real LLM provider requested in a non-live test; patch app.services.container instead")

    monkeypatch.setattr(factory, "create_llm", _refuse)
    factory._cached.cache_clear()
    factory._chain.cache_clear()
