import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import httpx2
import pytest
from pydantic import SecretStr

from app.brokers.base import BrokerError, OrderState, RefusedError
from app.brokers.webull import WebullBroker, WebullKeys, find_account_id, sign
from app.planner import Account, Order
from tests.fake_webull import KEYS, FakeWebull, error

pytestmark = pytest.mark.anyio

ORDER_ID = UUID("0198f3a2-7b1c-7def-8123-456789abcdef")


@pytest.fixture
def broker(fake: FakeWebull) -> WebullBroker:
    return WebullBroker(KEYS, "1090369621183459328")


def test_signs_a_request_like_the_documentation() -> None:
    """This is the example of https://developer.webull.co.th/apis/docs/authentication/signature

    The result there still is the one of MD5 and SHA-1, which the text no longer allows. The one in
    here is for the same request with SHA-256, and comes from openssl.
    """
    request = httpx2.Request(
        "POST",
        "https://api.webull.com.sg/trade/place_order",
        params={"a1": "webull", "a2": "123", "a3": "xxx", "q1": "yyy"},
        json={"k1": 123, "k2": "this is the api request body", "k3": True, "k4": {"foo": [1, 2]}},
    )
    keys = WebullKeys(
        app_key="776da210ab4a452795d74e726ebd74b6",
        app_secret=SecretStr("0f50a2e853334a9aae1a783bee120c1f"),
    )
    time = datetime(2022, 1, 4, 3, 55, 31, tzinfo=UTC)
    headers = sign(request, keys, time, "48ef5afed43d4d91ae514aaeafbc29ba")
    assert headers["x-timestamp"] == "2022-01-04T03:55:31Z"
    assert headers["x-signature"] == "mafoLh6ZyyaOs0UAHUagoSH2yXTDzlkRUuCR/Xjo7UE="


async def test_finds_the_account_of_the_keys(fake: FakeWebull) -> None:
    assert await find_account_id(KEYS) == "1090369621183459328"
    fake.answers["/trading/accounts/list"] = []
    with pytest.raises(BrokerError, match="no account"):
        await find_account_id(KEYS)


async def test_uses_a_token_again_until_webull_refuses_it(fake: FakeWebull) -> None:
    def count_tokens() -> int:
        return sum(request.url.path == "/auth/tokens/create" for request in fake.requests)

    await find_account_id(KEYS)
    await find_account_id(KEYS)
    assert count_tokens() == 1

    accounts = fake.answers["/trading/accounts/list"]
    fake.answers["/trading/accounts/list"] = error(401, "Insufficient permission")
    with pytest.raises(BrokerError, match="Insufficient permission"):
        await find_account_id(KEYS)
    fake.answers["/trading/accounts/list"] = accounts
    await find_account_id(KEYS)
    assert count_tokens() == 2


async def test_needs_a_token_that_is_ready(fake: FakeWebull) -> None:
    fake.answers["/auth/tokens/create"]["status"] = "PENDING"
    with pytest.raises(BrokerError, match="PENDING"):
        await find_account_id(KEYS)


async def test_reads_only_the_dollars_and_the_us_stocks(
    fake: FakeWebull, broker: WebullBroker
) -> None:
    fake.answers["/trading/assets/balances/get"] = {
        "total_asset_currency": "USD",
        "account_currency_assets": [
            {"currency": "THB", "cash_balance": "7", "buying_power": "7"},
            {"currency": "USD", "cash_balance": "485705.95", "buying_power": "484551"},
        ],
    }
    fake.answers["/trading/assets/positions/list"] = [
        {"symbol": "AAPL", "instrument_type": "EQUITY", "currency": "USD", "quantity": "1.5"},
        {"symbol": "MSFT", "instrument_type": "EQUITY", "currency": "USD", "quantity": "0"},
        {"symbol": "00700", "instrument_type": "EQUITY", "currency": "HKD", "quantity": "100"},
        {"symbol": "TSLA", "instrument_type": "OPTION", "currency": "USD", "quantity": "2"},
    ]
    assert await broker.get_account() == Account(
        cash=Decimal("485705.95"),
        buying_power=Decimal(484551),
        positions={"AAPL": Decimal("1.5")},
    )
    assert fake.requests[-1].url.params["account_id"] == "1090369621183459328"


async def test_finds_prices_of_stocks_and_funds(fake: FakeWebull, broker: WebullBroker) -> None:
    known: dict[str, dict[str, str | None]] = {
        "US_STOCK": {"AAPL": "200.5", "NEW": None},
        "US_ETF": {"SPY": "560"},
    }

    def answer(request: httpx2.Request) -> list[dict[str, str | None]]:
        prices = known[request.url.params["category"]]
        symbols = request.url.params["symbols"].split(",")
        return [{"symbol": name, "price": prices[name]} for name in symbols if name in prices]

    fake.answers["/market-data/stocks/snapshots/list"] = answer
    prices = await broker.get_prices(["SPY", "AAPL"])
    assert prices == {"AAPL": Decimal("200.5"), "SPY": Decimal(560)}
    with pytest.raises(BrokerError, match="no price for ABC, NEW"):
        await broker.get_prices(["SPY", "NEW", "ABC"])


async def test_sends_an_order(fake: FakeWebull, broker: WebullBroker) -> None:
    fake.answers["/trading/orders/place"] = {"client_order_id": "...", "order_id": "..."}
    # The database returns all 8 decimals
    await broker.send_order(ORDER_ID, Order("AAPL", "buy", Decimal("20.50000000")))
    request = fake.requests[-1]
    assert request.headers["category"] == "US_EQUITY"
    assert json.loads(request.content) == {
        "account_id": "1090369621183459328",
        "new_orders": [
            {
                "client_order_id": "0198f3a27b1c7def8123456789abcdef",
                "combo_type": "NORMAL",
                "symbol": "AAPL",
                "instrument_type": "EQUITY",
                "market": "US",
                "order_type": "MARKET",
                "quantity": "20.5",
                "side": "BUY",
                "time_in_force": "DAY",
                "entrust_type": "QTY",
                "support_trading_session": "CORE",
            }
        ],
    }


async def test_only_417_is_a_clear_no(fake: FakeWebull, broker: WebullBroker) -> None:
    order = Order("AAPL", "sell", Decimal(200))
    fake.answers["/trading/orders/place"] = error(417, "Not enough buying power")
    with pytest.raises(RefusedError, match="Not enough buying power"):
        await broker.send_order(ORDER_ID, order)

    def time_out(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("Too slow", request=request)

    # After these, the order can still be there
    for answer in (time_out, error(500, "Internal Server Error"), httpx2.Response(200, text="?")):
        fake.answers["/trading/orders/place"] = answer
        with pytest.raises(BrokerError) as raised:
            await broker.send_order(ORDER_ID, order)
        assert not isinstance(raised.value, RefusedError)


@pytest.mark.parametrize(
    ("answer", "state"),
    [
        ({"status": "SUBMITTED"}, OrderState("open")),
        ({"status": "PENDING", "filled_quantity": "0", "filled_price": "0"}, OrderState("open")),
        (
            {"status": "PARTIAL_FILLED", "filled_quantity": "5", "filled_price": "200.1"},
            OrderState("open", Decimal(5), Decimal("200.1")),
        ),
        (
            {"status": "FILLED", "filled_quantity": "20.5", "filled_price": "200.2"},
            OrderState("filled", Decimal("20.5"), Decimal("200.2")),
        ),
        (
            {"status": "CANCELED", "filled_quantity": "5", "filled_price": "200.1"},
            OrderState("failed", Decimal(5), Decimal("200.1"), "Webull canceled the order"),
        ),
        (
            {"status": "FAILED", "filled_quantity": None, "filled_price": None},
            OrderState("failed", error="Webull could not fill the order"),
        ),
    ],
)
async def test_finds_an_order(
    fake: FakeWebull, broker: WebullBroker, answer: dict[str, str | None], state: OrderState
) -> None:
    fake.answers["/trading/orders/get"] = {"combo_type": "NORMAL", "orders": [answer]}
    assert await broker.find_order(ORDER_ID) == state
    assert fake.requests[-1].url.params["client_order_id"] == ORDER_ID.hex


async def test_knows_when_there_is_no_order(fake: FakeWebull, broker: WebullBroker) -> None:
    fake.answers["/trading/orders/get"] = error(417, "The order does not exist")
    assert await broker.find_order(ORDER_ID) is None
    fake.answers["/trading/orders/get"] = {"orders": []}
    assert await broker.find_order(ORDER_ID) is None


async def test_does_not_guess_what_a_new_status_means(
    fake: FakeWebull, broker: WebullBroker, caplog: pytest.LogCaptureFixture
) -> None:
    fake.answers["/trading/orders/get"] = {"orders": [{"status": "HALTED"}]}
    with pytest.raises(BrokerError, match="does not understand"):
        await broker.find_order(ORDER_ID)
    # The log says which field it is
    assert "'orders', 0, 'status'" in caplog.text


@pytest.mark.parametrize(
    ("time", "is_open"),
    [
        # New York is 5 hours behind UTC in winter, and 4 hours in summer
        ("2026-12-28T14:29:59Z", False),
        ("2026-12-28T14:30:00Z", True),
        ("2026-12-28T20:59:59Z", True),
        ("2026-12-28T21:00:00Z", False),
        ("2026-07-06T13:30:00Z", True),
        ("2026-07-06T20:00:00Z", False),
        # A Saturday
        ("2026-12-26T16:00:00Z", False),
    ],
)
def test_knows_the_trading_hours(time: str, is_open: bool) -> None:
    assert WebullBroker(KEYS, "").is_open(datetime.fromisoformat(time)) is is_open
