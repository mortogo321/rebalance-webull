"""Trades in a test account at Webull Thailand.

This follows https://developer.webull.co.th/apis/docs and the official SDK for Python.
"""

import hmac
import logging
import secrets
from base64 import b64encode
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from itertools import batched
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx2
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError

from app.brokers.base import BrokerError, OrderState, RefusedError
from app.planner import Account, Order

logger = logging.getLogger(__name__)

# Only the test system. There is no setting for it, so nobody can trade with real money by mistake
client = httpx2.AsyncClient(base_url="https://th-api.uat.webullbroker.com", timeout=5)

NEW_YORK = ZoneInfo("America/New_York")
TOKEN_LIFE = timedelta(hours=1)


class WebullKeys(BaseModel):
    model_config = ConfigDict(frozen=True)

    # This one is in a header of each request
    app_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$", max_length=200)]
    # This one only signs the requests, and never leaves the API
    app_secret: Annotated[SecretStr, Field(min_length=1, max_length=200)]


class Token(BaseModel):
    token: str
    status: Literal["PENDING", "NORMAL", "INVALID", "EXPIRED"]


class AccountInfo(BaseModel):
    account_id: str


class CurrencyAssets(BaseModel):
    currency: str
    cash_balance: Decimal
    buying_power: Decimal


class Balance(BaseModel):
    account_currency_assets: list[CurrencyAssets]


class Position(BaseModel):
    symbol: str
    instrument_type: str
    currency: str
    quantity: Decimal


class Snapshot(BaseModel):
    symbol: str
    price: Decimal | None = None


class OrderInfo(BaseModel):
    # With another status, nobody knows if the order is done. So that is an error.
    status: Literal["PENDING", "SUBMITTED", "PARTIAL_FILLED", "FILLED", "CANCELED", "FAILED"]
    filled_quantity: Decimal | None = None
    filled_price: Decimal | None = None


class OrderAnswer(BaseModel):
    orders: list[OrderInfo]


class ErrorAnswer(BaseModel):
    message: str


# The tokens, and until when to use them. Only in memory, because a token is a secret too.
_tokens: dict[WebullKeys, tuple[str, datetime]] = {}


def sign(request: httpx2.Request, keys: WebullKeys, now: datetime, nonce: str) -> dict[str, str]:
    """Return the headers that show Webull who sent this request, and that nobody changed it.

    https://developer.webull.co.th/apis/docs/authentication/signature
    """
    headers = {
        "x-app-key": keys.app_key,
        "x-signature-algorithm": "HMAC-SHA256",
        "x-signature-nonce": nonce,
        "x-signature-version": "1.0",
        "x-timestamp": f"{now:%Y-%m-%dT%H:%M:%SZ}",
    }
    values = headers | {"host": request.url.host} | dict(request.url.params)
    parts = [request.url.path, *(f"{name}={value}" for name, value in sorted(values.items()))]
    if request.content:
        parts.append(sha256(request.content).hexdigest().upper())
    text = quote("&".join(parts), safe="")
    key = f"{keys.app_secret.get_secret_value()}&"
    signature = hmac.digest(key.encode(), text.encode(), "sha256")
    return headers | {"x-signature": b64encode(signature).decode()}


async def _send[T](
    answer: type[T],
    keys: WebullKeys,
    method: str,
    path: str,
    *,
    params: Mapping[str, str] | None = None,
    body: Any = None,
    headers: Mapping[str, str] | None = None,
) -> T:
    request = client.build_request(method, path, params=params, json=body, headers=headers)
    request.headers["x-version"] = "v3"
    request.headers.update(sign(request, keys, datetime.now(UTC), secrets.token_hex(16)))
    try:
        response = await client.send(request)
    except httpx2.RequestError:
        raise BrokerError("Webull does not answer") from None

    if not response.is_success:
        try:
            message = ErrorAnswer.model_validate_json(response.content).message
        except ValidationError:
            message = f"status {response.status_code}"
        if response.status_code == 417:
            raise RefusedError(f"Webull says: {message}")
        if response.status_code in (401, 403):
            # Maybe only the token is too old, so the next request gets a new one
            _tokens.pop(keys, None)
        raise BrokerError(f"Webull does not accept the request: {message}")

    try:
        return TypeAdapter(answer).validate_json(response.content)
    except ValidationError as error:
        # Without the values, because they can contain a token
        problems = error.errors(include_url=False, include_input=False, include_context=False)
        logger.warning("Webull sent an unknown answer to %s: %s", path, problems)
        raise BrokerError("Webull sent an answer that this app does not understand") from None


async def _get_token(keys: WebullKeys) -> str:
    token, end = _tokens.get(keys, (None, None))
    if token and end and datetime.now(UTC) < end:
        return token
    answer = await _send(Token, keys, "POST", "/auth/tokens/create")
    if answer.status != "NORMAL":
        raise BrokerError(f"Webull did not accept the keys: the token is {answer.status}")
    _tokens[keys] = (answer.token, datetime.now(UTC) + TOKEN_LIFE)
    return answer.token


async def _get[T](answer: type[T], keys: WebullKeys, path: str, **params: str) -> T:
    headers = {"x-access-token": await _get_token(keys)}
    return await _send(answer, keys, "GET", path, params=params, headers=headers)


async def find_account_id(keys: WebullKeys) -> str:
    """Return the account of these keys. This also shows that the keys work."""
    accounts = await _get(list[AccountInfo], keys, "/trading/accounts/list")
    if not accounts:
        raise BrokerError("Webull has no account for these keys")
    return accounts[0].account_id


class WebullBroker:
    def __init__(self, keys: WebullKeys, account_id: str) -> None:
        self.keys = keys
        self.account_id = account_id

    def is_open(self, now: datetime) -> bool:
        """Say if this is a normal trading hour. On a holiday, Webull refuses the orders."""
        local = now.astimezone(NEW_YORK)
        return local.weekday() < 5 and time(9, 30) <= local.time() < time(16)

    async def get_account(self) -> Account:
        balance = await _get(
            Balance, self.keys, "/trading/assets/balances/get", account_id=self.account_id
        )
        positions = await _get(
            list[Position], self.keys, "/trading/assets/positions/list", account_id=self.account_id
        )
        dollars = [item for item in balance.account_currency_assets if item.currency == "USD"]
        return Account(
            cash=sum((item.cash_balance for item in dollars), Decimal(0)),
            buying_power=sum((item.buying_power for item in dollars), Decimal(0)),
            # Not the options, and not the stocks of other countries
            positions={
                item.symbol: item.quantity
                for item in positions
                if item.instrument_type == "EQUITY" and item.currency == "USD" and item.quantity > 0
            },
        )

    async def get_prices(self, symbols: Collection[str]) -> dict[str, Decimal]:
        prices: dict[str, Decimal] = {}
        # Webull wants to know what the symbols are, but nothing in an account says that
        for category in ("US_STOCK", "US_ETF"):
            for batch in batched(sorted(set(symbols) - prices.keys()), 100, strict=False):
                snapshots = await _get(
                    list[Snapshot],
                    self.keys,
                    "/market-data/stocks/snapshots/list",
                    symbols=",".join(batch),
                    category=category,
                )
                prices |= {item.symbol: item.price for item in snapshots if item.price}
        if missing := sorted(set(symbols) - prices.keys()):
            raise BrokerError(f"Webull has no price for {', '.join(missing)}")
        return prices

    async def send_order(self, order_id: UUID, order: Order) -> None:
        body = {
            "account_id": self.account_id,
            "new_orders": [
                {
                    # At most 32 characters
                    "client_order_id": order_id.hex,
                    "combo_type": "NORMAL",
                    "symbol": order.symbol,
                    "instrument_type": "EQUITY",
                    "market": "US",
                    "order_type": "MARKET",
                    "quantity": f"{order.quantity.normalize():f}",
                    "side": order.side.upper(),
                    "time_in_force": "DAY",
                    "entrust_type": "QTY",
                    "support_trading_session": "CORE",
                }
            ],
        }
        # The SDK sends the category too
        headers = {"x-access-token": await _get_token(self.keys), "category": "US_EQUITY"}
        await _send(object, self.keys, "POST", "/trading/orders/place", body=body, headers=headers)

    async def find_order(self, order_id: UUID) -> OrderState | None:
        try:
            answer = await _get(
                OrderAnswer,
                self.keys,
                "/trading/orders/get",
                account_id=self.account_id,
                client_order_id=order_id.hex,
            )
        except RefusedError as error:
            # The documentation does not say how this looks for an unknown order
            logger.warning("No answer about the order %s. %s", order_id, error)
            return None
        if not answer.orders:
            return None
        order = answer.orders[0]
        filled = order.filled_quantity or Decimal(0)
        # A price of zero means that nothing is filled
        price = order.filled_price or None
        match order.status:
            case "FILLED":
                return OrderState("filled", filled, price)
            case "CANCELED":
                return OrderState("failed", filled, price, "Webull canceled the order")
            case "FAILED":
                return OrderState("failed", filled, price, "Webull could not fill the order")
            case _:
                return OrderState("open", filled, price)
