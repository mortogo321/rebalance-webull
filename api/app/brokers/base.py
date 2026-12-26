"""What the engine needs from a broker."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from app.planner import Account, Order


class BrokerError(Exception):
    """Something is wrong, and the message tells the user what.

    When this comes from send_order, the order can still have arrived.
    """


class RefusedError(BrokerError):
    """The broker said no, so there is no order."""


@dataclass(frozen=True)
class OrderState:
    status: Literal["open", "filled", "failed"]
    # An order that failed can still have filled a part
    filled_quantity: Decimal = Decimal(0)
    # The average of what was filled
    price: Decimal | None = None
    error: str | None = None


class Broker(Protocol):
    def is_open(self, now: datetime) -> bool:
        """Say if the broker accepts orders at this time."""

    async def get_account(self) -> Account: ...

    async def get_prices(self, symbols: Collection[str]) -> dict[str, Decimal]:
        """Return a price for every symbol, or raise a BrokerError."""

    async def send_order(self, order_id: UUID, order: Order) -> None: ...

    async def find_order(self, order_id: UUID) -> OrderState | None:
        """Return None if the broker does not know the order."""
