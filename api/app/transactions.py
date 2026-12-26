"""The log of all orders that are done. It stays when the user deletes the bot."""

import logging
from collections.abc import Collection
from uuid import UUID

from app.database import Connection

logger = logging.getLogger(__name__)


async def log_transactions(connection: Connection, order_ids: Collection[UUID]) -> None:
    """Add these orders to the log. This belongs into the transaction that finishes them."""
    cursor = await connection.execute(t"""
        INSERT INTO transactions (
            id, user_id, bot_name, key_hint, reason, symbol, side, quantity, status,
            filled_quantity, price, error
        )
        SELECT orders.id, bots.user_id, bots.name, webull_accounts.key_hint, runs.reason,
            orders.symbol, orders.side, orders.quantity, orders.status,
            orders.filled_quantity, orders.price, orders.error
        FROM orders
            JOIN runs ON runs.id = orders.run_id
            JOIN bots ON bots.id = runs.bot_id
            LEFT JOIN private.webull_accounts ON webull_accounts.user_id = bots.user_id
        WHERE orders.id = ANY({list(order_ids)})
        RETURNING *, trim_scale(quantity) AS wanted, trim_scale(filled_quantity) AS filled
    """)
    for row in await cursor.fetchall():
        logger.info(
            "Order %(id)s of the user %(user_id)s %(status)s: %(side)s %(symbol)s,"
            " %(filled)s of %(wanted)s shares, amount %(amount)s, error %(error)s",
            row,
        )
