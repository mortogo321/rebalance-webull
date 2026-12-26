"""Checks the accounts of all users, again and again."""

import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID

from app.brokers.base import BrokerError
from app.database import AccountBusyError, lock_account, pool
from app.engine import check_account
from app.settings import settings

logger = logging.getLogger(__name__)

# At the same time, so that a slow account does not stop all others
MAX_CHECKS = 4


async def run_scheduler() -> None:
    while True:
        try:
            await check_all_accounts()
        except Exception:
            logger.exception("Could not find out which accounts need a check")
        await asyncio.sleep(settings.CHECK_INTERVAL)


async def check_all_accounts() -> None:
    """Check each account with a bot that may trade, or that still waits for its orders."""
    async with pool.connection() as connection:
        cursor = await connection.execute("""
            SELECT DISTINCT user_id
            FROM bots LEFT JOIN runs ON runs.bot_id = bots.id AND runs.status = 'running'
            WHERE bots.status = 'running' OR runs.id IS NOT NULL
        """)
        rows = await cursor.fetchall()
    slots = asyncio.Semaphore(MAX_CHECKS)
    async with asyncio.TaskGroup() as tasks:
        for row in rows:
            tasks.create_task(_check(row["user_id"], slots))


async def _check(user_id: UUID, slots: asyncio.Semaphore) -> None:
    async with slots:
        try:
            async with lock_account(user_id, wait=False) as connection:
                await check_account(connection, user_id, datetime.now(UTC))
        except AccountBusyError:
            # The user changes something right now, and the next check comes soon
            pass
        except BrokerError as error:
            logger.warning("Could not check the account of the user %s: %s", user_id, error)
        except Exception:
            logger.exception("Could not check the account of the user %s", user_id)
