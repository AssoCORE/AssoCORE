"""
Shared test fixtures.

Strategy:
- One SQLite in-memory database for the entire test session (fast, no MariaDB needed).
- Tables created once; roles seeded once.  Tests use unique usernames so they never step on
  each other and no per-test teardown is required.
- fakeredis replaces redis so TokenStore rotation / revocation works without a real redis.
- Nextcloud calls are patched out so tests run fully offline.
"""

import os
from unittest.mock import AsyncMock, patch

# Before the app is imported: app.core.security reads it once. 4 is bcrypt's minimum;
# production keeps 12 (#405).
os.environ.setdefault("BCRYPT_ROUNDS", "4")

import pytest

import fakeredis
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.rate_limit import limiter
from app.core.tokens import TokenStore, _CONSUME_LUA, get_token_store
from app.db.database import Base, get_session
from app.db.models import Role
from app.main import app

_TEST_DB_URL = "sqlite+aiosqlite:///:memory:"
_engine = None
_session_factory = None


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _setup_db():
    global _engine, _session_factory
    _engine = create_async_engine(_TEST_DB_URL, echo=False)
    _session_factory = async_sessionmaker(
        _engine, expire_on_commit=False, class_=AsyncSession
    )
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with _session_factory() as s:
        s.add_all(
            [
                Role(name=n)
                for n in ("member", "admin", "staff", "communication", "treasurer")
            ]
        )
        await s.commit()
    yield
    await _engine.dispose()


@pytest.fixture(autouse=True)
def _no_nextcloud_sync():
    """Registration and role changes queue a Nextcloud groups-and-quota sync
    (#250): a no-op here, so job tests see only their own work. Its own tests
    override this fixture."""
    with patch("app.core.shared_folders.sync_member", new_callable=AsyncMock):
        yield


@pytest_asyncio.fixture
async def db_session():
    async with _session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session):
    fake_redis = fakeredis.FakeAsyncRedis(decode_responses=True)

    async def _get_session():
        yield db_session

    def _get_store():
        store = object.__new__(TokenStore)
        store._redis = fake_redis
        store._consume = fake_redis.register_script(_CONSUME_LUA)
        return store

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[get_token_store] = _get_store

    with (
        patch("app.core.accounts.provision_nc_user", return_value=None),
        patch("app.routes.user._sync_nc_account", new_callable=AsyncMock),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as ac:
            yield ac

    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _disable_rate_limiter():
    """Turn off rate limiting for every test — not under test here, and 5/min trips fast."""
    limiter.enabled = False
    yield
    limiter.enabled = True


@pytest.fixture(autouse=True)
def fake_shared_redis(monkeypatch):
    """The process-wide redis client (real-time pub/sub) backed by fakeredis.

    Returns the FakeServer, so a test can open a second client on it: a second
    backend replica sharing the same redis.
    """
    from app.core import redis_client

    server = fakeredis.FakeServer()
    monkeypatch.setattr(
        redis_client,
        "_client",
        fakeredis.FakeAsyncRedis(server=server, decode_responses=True),
    )
    return server
