import os
import secrets
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx2
import psycopg
import pytest
from psycopg.sql import SQL, Identifier

# The app reads its settings when it is imported. Only the passwords of the database are from .env.
os.environ |= {
    "LOG_LEVEL": "INFO",
    "JWT_SECRET": secrets.token_hex(32),
    "ENCRYPTION_KEY": secrets.token_hex(32),
    "POSTGRES_DB": "rebalance_test",
}

from app.brokers import webull
from app.database import Connection, lock_account, pool
from app.migrate import MigrationSettings, migrate
from tests.fake_webull import FakeWebull


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    """Run all tests that are async in one event loop, which the database pool needs."""
    return "asyncio"


@pytest.fixture(scope="session")
async def database(anyio_backend: str) -> AsyncIterator[None]:
    """Create a database for the tests only, so that they never touch your bots."""
    settings = MigrationSettings()
    with psycopg.connect(
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        user="postgres",
        password=settings.POSTGRES_PASSWORD.get_secret_value(),
        autocommit=True,
    ) as server:
        name = settings.POSTGRES_DB
        if not server.execute("SELECT FROM pg_database WHERE datname = %s", (name,)).rowcount:
            server.execute(SQL("CREATE DATABASE {}").format(Identifier(name)))
    migrate(settings)

    # Some tests wait for a lock that they never get
    assert isinstance(pool.kwargs, dict)
    pool.kwargs["options"] = "-c lock_timeout=100ms"
    async with pool:
        yield


@pytest.fixture
async def user_id(database: None) -> UUID:
    """Return a new user in a database without bots."""
    async with pool.connection() as connection:
        await connection.execute("""
            DELETE FROM bots;
            DELETE FROM private.webull_accounts;
            DELETE FROM private.paper_trades;
        """)
    return uuid4()


@pytest.fixture
async def connection(user_id: UUID) -> AsyncIterator[Connection]:
    async with lock_account(user_id) as connection:
        yield connection


@pytest.fixture
async def fake(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FakeWebull]:
    fake = FakeWebull()
    monkeypatch.setattr(webull, "RETRY_WAITS", (0, 0, 0))
    url = webull.client.base_url
    async with httpx2.AsyncClient(base_url=url, transport=httpx2.MockTransport(fake)) as client:
        monkeypatch.setattr(webull, "client", client)
        yield fake
