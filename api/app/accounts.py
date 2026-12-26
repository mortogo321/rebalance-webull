"""Every user has one account: with paper money, until they connect their test account at Webull."""

import json
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel

from app.brokers.base import Broker, BrokerError
from app.brokers.paper import PaperBroker
from app.brokers.webull import WebullBroker, WebullKeys
from app.database import Connection
from app.keys import decrypt, encrypt
from app.planner import to_cents
from app.transactions import log_transactions


class Position(BaseModel):
    symbol: str
    quantity: Decimal
    price: Decimal
    value: Decimal


class AccountInfo(BaseModel):
    # The cash and the positions together
    total: Decimal
    cash: Decimal
    positions: list[Position]


class WebullConnection(BaseModel):
    key_hint: str
    connected_at: datetime


async def open_broker(connection: Connection, user_id: UUID, now: datetime) -> Broker:
    cursor = await connection.execute(t"""
        SELECT account_id, encrypted_keys FROM private.webull_accounts WHERE user_id = {user_id}
    """)
    row = await cursor.fetchone()
    if not row:
        return PaperBroker(connection, user_id, now)
    text = decrypt(row["encrypted_keys"], user_id)
    if text is None:
        raise BrokerError("The Webull keys cannot be decrypted. Please connect the account again.")
    return WebullBroker(WebullKeys.model_validate_json(text), row["account_id"])


async def read_account(connection: Connection, user_id: UUID, now: datetime) -> AccountInfo:
    broker = await open_broker(connection, user_id, now)
    account = await broker.get_account()
    prices = await broker.get_prices(account.positions.keys())
    positions = [
        Position(
            symbol=symbol,
            quantity=quantity,
            price=prices[symbol],
            value=to_cents(quantity * prices[symbol]),
        )
        for symbol, quantity in sorted(account.positions.items())
    ]
    total = account.cash + sum(position.value for position in positions)
    return AccountInfo(total=total, cash=account.cash, positions=positions)


async def find_connection(connection: Connection, user_id: UUID) -> WebullConnection | None:
    """Return what users may see of their Webull account, or None if they use paper money."""
    async with connection.cursor(row_factory=class_row(WebullConnection)) as cursor:
        await cursor.execute(t"""
            SELECT key_hint, connected_at FROM private.webull_accounts WHERE user_id = {user_id}
        """)
        return await cursor.fetchone()


async def leave_account(connection: Connection, user_id: UUID) -> None:
    """Stop everything that belongs to the account until now.

    The bots do not go on by themselves, because the next account has other stocks.
    """
    reason = "The user changed the account before this order was done"
    cursor = await connection.execute(t"""
        UPDATE orders SET status = 'failed', error = {reason}
        FROM runs JOIN bots ON bots.id = runs.bot_id
        WHERE runs.id = orders.run_id AND bots.user_id = {user_id} AND orders.status = 'open'
        RETURNING orders.id
    """)
    await log_transactions(connection, [row["id"] for row in await cursor.fetchall()])
    await connection.execute(t"""
        UPDATE runs SET status = 'failed', finished_at = now()
        FROM bots WHERE bots.id = runs.bot_id AND bots.user_id = {user_id}
            AND runs.status = 'running'
    """)
    await connection.execute(t"""
        UPDATE bots SET status = 'paused', next_run_at = NULL, retry_at = NULL,
            checked_at = NULL, drift_bps = NULL, allocation = NULL, note = NULL
        WHERE user_id = {user_id}
    """)


async def connect_webull(
    connection: Connection, user_id: UUID, keys: WebullKeys, account_id: str
) -> None:
    secret = keys.app_secret.get_secret_value()
    encrypted_keys = encrypt(json.dumps({"app_key": keys.app_key, "app_secret": secret}), user_id)
    key_hint = keys.app_key[-4:]
    async with connection.transaction():
        await leave_account(connection, user_id)
        await connection.execute(t"DELETE FROM private.webull_accounts WHERE user_id = {user_id}")
        await connection.execute(t"""
            INSERT INTO private.webull_accounts (user_id, account_id, encrypted_keys, key_hint)
            VALUES ({user_id}, {account_id}, {encrypted_keys}, {key_hint})
        """)


async def disconnect_webull(connection: Connection, user_id: UUID) -> None:
    async with connection.transaction():
        await leave_account(connection, user_id)
        await connection.execute(t"DELETE FROM private.webull_accounts WHERE user_id = {user_id}")
