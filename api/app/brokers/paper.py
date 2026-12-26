"""Trades with paper money, so that everybody can try a bot without a Webull account.

The prices are made up. They are the same for everybody, and they move all the time.
"""

from collections.abc import Collection
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from app.brokers.base import OrderState, RefusedError
from app.database import Connection
from app.planner import Account, Order, to_cents

START_CASH = Decimal(100_000)
# The seconds from one random point to the next, and how much they change the price at most
WAVES = ((600, 0.01), (10_800, 0.04), (259_200, 0.15))


def _random(*parts: object) -> float:
    """Return a number between -1 and 1. It is always the same for the same parts."""
    digest = sha256(" ".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8]) / 2**63 - 1


def make_price(symbol: str, now: datetime) -> Decimal:
    price = 260 + 240 * _random(symbol)
    for seconds, change in WAVES:
        step, past = divmod(now.timestamp(), seconds)
        start = _random(symbol, seconds, step)
        end = _random(symbol, seconds, step + 1)
        price *= 1 + change * (start + (end - start) * past / seconds)
    return to_cents(Decimal(price))


class PaperBroker:
    """An account is the sum of its trades. There are no fees, and orders are filled at once."""

    def __init__(self, connection: Connection, user_id: UUID, now: datetime) -> None:
        self.connection = connection
        self.user_id = user_id
        # The time stands still, so that a run buys for the prices of its plan
        self.now = now

    def is_open(self, now: datetime) -> bool:
        return True

    async def get_account(self) -> Account:
        cursor = await self.connection.execute(t"""
            SELECT symbol, sum(quantity) AS quantity, sum(round(quantity * price, 2)) AS cost
            FROM private.paper_trades WHERE user_id = {self.user_id} GROUP BY symbol
        """)
        rows = await cursor.fetchall()
        cash = START_CASH - sum(row["cost"] for row in rows)
        return Account(
            cash, cash, {row["symbol"]: row["quantity"] for row in rows if row["quantity"]}
        )

    async def get_prices(self, symbols: Collection[str]) -> dict[str, Decimal]:
        return {symbol: make_price(symbol, self.now) for symbol in symbols}

    async def send_order(self, order_id: UUID, order: Order) -> None:
        price = make_price(order.symbol, self.now)
        account = await self.get_account()
        if order.side == "buy":
            quantity = order.quantity
            if to_cents(quantity * price) > account.cash:
                raise RefusedError("There is not enough cash")
        else:
            quantity = -order.quantity
            if order.quantity > account.positions.get(order.symbol, 0):
                raise RefusedError("There are not enough shares")
        await self.connection.execute(t"""
            INSERT INTO private.paper_trades (id, user_id, symbol, quantity, price)
            VALUES ({order_id}, {self.user_id}, {order.symbol}, {quantity}, {price})
        """)

    async def find_order(self, order_id: UUID) -> OrderState | None:
        cursor = await self.connection.execute(t"""
            SELECT abs(quantity) AS quantity, price FROM private.paper_trades
            WHERE id = {order_id} AND user_id = {self.user_id}
        """)
        row = await cursor.fetchone()
        return OrderState("filled", row["quantity"], row["price"]) if row else None
