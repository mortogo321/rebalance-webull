import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.errors import LockNotAvailable
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import set_json_dumps
from psycopg_pool import AsyncConnectionPool

from app.settings import settings

# The queries in this app are t-strings: psycopg sends each {value} separately, never as SQL

type Connection = AsyncConnection[DictRow]

# Decimals become strings, because numbers in JSON are not exact
set_json_dumps(partial(json.dumps, default=str))

pool = AsyncConnectionPool[AsyncConnection[DictRow]](
    connection_class=AsyncConnection[DictRow],
    kwargs={
        "host": settings.POSTGRES_HOST,
        "port": settings.POSTGRES_PORT,
        "dbname": settings.POSTGRES_DB,
        "user": "api",
        "password": settings.API_DB_PASSWORD.get_secret_value(),
        "connect_timeout": 5,
        "options": "-c statement_timeout=30s -c lock_timeout=10s",
        "autocommit": True,
        "row_factory": dict_row,
    },
    min_size=1,
    max_size=10,
    # Seconds to wait for a free connection
    timeout=5,
    check=AsyncConnectionPool.check_connection,
    open=False,
)


class AccountBusyError(Exception):
    """Something else works on this account right now."""


@asynccontextmanager
async def lock_account(user_id: UUID, *, wait: bool = True) -> AsyncIterator[Connection]:
    """Let only one task at a time change the bots of a user, or trade for them.

    This also works with several servers. The lock belongs to the connection: when it breaks,
    the lock ends, but then the task cannot write anything either.
    """
    key = int.from_bytes(user_id.bytes[:8], signed=True)
    async with pool.connection() as connection:
        try:
            if wait:
                # Until lock_timeout
                await connection.execute(t"SELECT pg_advisory_lock({key})")
            else:
                cursor = await connection.execute(t"SELECT pg_try_advisory_lock({key}) AS locked")
                row = await cursor.fetchone()
                if not row or not row["locked"]:
                    raise AccountBusyError
            yield connection
        except LockNotAvailable:
            raise AccountBusyError from None
        finally:
            # All, because it is not clear if there is a lock when somebody stopped this task
            await connection.execute("SELECT pg_advisory_unlock_all()")
