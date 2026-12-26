from collections import defaultdict
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg.errors import InsufficientPrivilege

from app import engine
from app.accounts import connect_webull, disconnect_webull
from app.bots import BotInput, find_active_bot, pause_bot, save_bot, start_bot
from app.brokers.base import Broker, BrokerError, OrderState, RefusedError
from app.brokers.paper import START_CASH, PaperBroker
from app.database import AccountBusyError, Connection, lock_account
from app.engine import MARKET_CLOSED, Check, check_account
from app.planner import Account, Order
from tests.fake_webull import KEYS

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 1, 15, tzinfo=UTC)
SECOND = timedelta(seconds=1)
MINUTE = timedelta(minutes=1)


class FakeBroker:
    """A broker that needs some time for an order. The test says when it is filled."""

    def __init__(self) -> None:
        self.cash = Decimal(10_000)
        self.positions: dict[str, Decimal] = {}
        self.prices = {"AAPL": Decimal(100), "MSFT": Decimal(200), "TSLA": Decimal(50)}
        self.market_is_open = True
        self.orders: dict[UUID, Order] = {}
        self.states: dict[UUID, OrderState] = {}
        # Symbol -> what goes wrong with its order
        self.problems: dict[str, Exception] = {}

    def fill(self) -> None:
        for order_id, state in self.states.items():
            if state.status == "open":
                order = self.orders[order_id]
                quantity = order.quantity if order.side == "buy" else -order.quantity
                price = self.prices[order.symbol]
                self.cash -= quantity * price
                self.positions[order.symbol] = self.positions.get(order.symbol, 0) + quantity
                self.states[order_id] = OrderState("filled", order.quantity, price)

    def is_open(self, now: datetime) -> bool:
        return self.market_is_open

    async def get_account(self) -> Account:
        held = {symbol: quantity for symbol, quantity in self.positions.items() if quantity}
        return Account(self.cash, self.cash, held)

    async def get_prices(self, symbols: Collection[str]) -> dict[str, Decimal]:
        return {symbol: self.prices[symbol] for symbol in symbols}

    async def send_order(self, order_id: UUID, order: Order) -> None:
        if problem := self.problems.get(order.symbol):
            raise problem
        self.orders[order_id] = order
        self.states[order_id] = OrderState("open")

    async def find_order(self, order_id: UUID) -> OrderState | None:
        return self.states.get(order_id)


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> FakeBroker:
    broker = FakeBroker()

    async def open_broker(*_: object) -> Broker:
        return broker

    monkeypatch.setattr(engine, "open_broker", open_broker)
    return broker


async def add_bot(
    connection: Connection,
    user_id: UUID,
    *,
    interval_minutes: int | None = 60,
    drift_limit_bps: int | None = None,
    allow_fractional: bool = False,
) -> UUID:
    """Start a bot with one half in AAPL and one half in MSFT."""
    bot_id = uuid4()
    bot = BotInput.model_validate(
        {
            "name": "My bot",
            "targets": [
                {"symbol": "AAPL", "weight_bps": 5000},
                {"symbol": "MSFT", "weight_bps": 5000},
            ],
            "investment_amount": 10_000,
            "interval_minutes": interval_minutes,
            "drift_limit_bps": drift_limit_bps,
            "min_order_value": 1,
            "cash_buffer_bps": 0,
            "allow_fractional": allow_fractional,
        }
    )
    await save_bot(connection, user_id, bot_id, bot)
    await start_bot(connection, bot_id, NOW)
    return bot_id


async def read_bot(connection: Connection, bot_id: UUID) -> dict[str, Any]:
    cursor = await connection.execute(t"SELECT * FROM bots WHERE id = {bot_id}")
    row = await cursor.fetchone()
    assert row
    return row


async def read_runs(connection: Connection, bot_id: UUID) -> list[dict[str, Any]]:
    cursor = await connection.execute(t"""
        SELECT *, ARRAY (
            SELECT concat_ws(' ', side, trim_scale(quantity), symbol, orders.status)
            FROM orders WHERE run_id = runs.id ORDER BY created_at, symbol
        ) AS orders
        FROM runs WHERE bot_id = {bot_id} ORDER BY started_at
    """)
    return await cursor.fetchall()


async def read_log(connection: Connection, user_id: UUID) -> list[dict[str, Any]]:
    cursor = await connection.execute(t"""
        SELECT * FROM transactions WHERE user_id = {user_id} ORDER BY finished_at, symbol
    """)
    return await cursor.fetchall()


async def test_buys_only_when_the_sells_are_done(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    broker.cash = Decimal(0)
    broker.positions = {"TSLA": Decimal(200)}
    bot_id = await add_bot(connection, user_id)

    # The market needs some time. Until then, the bot sends nothing else.
    for minutes in range(5):
        assert await check_account(connection, user_id, NOW + minutes * MINUTE) is None
        [run] = await read_runs(connection, bot_id)
        assert (run["status"], run["orders"]) == ("running", ["sell 200 TSLA open"])
        assert len(broker.orders) == 1

    broker.fill()
    await check_account(connection, user_id, NOW + 5 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert run["status"] == "running"
    assert run["orders"] == ["sell 200 TSLA filled", "buy 50 AAPL open", "buy 25 MSFT open"]

    broker.fill()
    await check_account(connection, user_id, NOW + 6 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["skipped"]) == ("succeeded", {})
    assert run["orders"] == ["sell 200 TSLA filled", "buy 50 AAPL filled", "buy 25 MSFT filled"]
    assert (run["started_at"], run["finished_at"]) == (NOW, NOW + 6 * MINUTE)
    # The history shows the account before the run, and the bot shows it now
    assert (run["reason"], run["drift_bps"]) == ("The bot was due", 10_000)
    bot = await read_bot(connection, bot_id)
    assert (bot["drift_bps"], bot["checked_at"]) == (0, NOW + 6 * MINUTE)
    assert [weight["quantity"] for weight in bot["allocation"]] == ["50", "25"]


async def test_trades_when_it_is_due(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    broker.cash = Decimal(0)
    broker.positions = {"AAPL": Decimal(50), "MSFT": Decimal(25)}
    bot_id = await add_bot(connection, user_id, interval_minutes=60)

    # A run without orders is in the history too, so that users see that the bot works
    for seconds in (0, 1, 3599, 3600, 3601):
        await check_account(connection, user_id, NOW + seconds * SECOND)
    runs = await read_runs(connection, bot_id)
    assert [(run["status"], run["orders"]) for run in runs] == [("succeeded", [])] * 2
    assert [run["started_at"] for run in runs] == [NOW, NOW + 60 * MINUTE]
    assert (await read_bot(connection, bot_id))["next_run_at"] == NOW + 120 * MINUTE


async def test_trades_when_the_drift_is_too_high(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    bot_id = await add_bot(connection, user_id, interval_minutes=None, drift_limit_bps=500)
    await check_account(connection, user_id, NOW)
    broker.fill()
    await check_account(connection, user_id, NOW + MINUTE)
    assert (await read_bot(connection, bot_id))["next_run_at"] is None

    # 6000 of 11,000 are 54.55 %
    broker.prices["AAPL"] = Decimal(120)
    await check_account(connection, user_id, NOW + 2 * MINUTE)
    assert (await read_bot(connection, bot_id))["drift_bps"] == 1000
    runs = await read_runs(connection, bot_id)
    assert [run["reason"] for run in runs] == ["The bot was due", "The drift was 10.00 %"]


async def test_starts_no_run_for_a_drift_that_it_cannot_change(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    broker.cash = Decimal(150)
    broker.positions = {"AAPL": Decimal(1)}
    broker.prices["MSFT"] = Decimal(200)
    bot_id = await add_bot(connection, user_id, drift_limit_bps=500)
    await check_account(connection, user_id, NOW)

    note = await check_account(connection, user_id, NOW + MINUTE)
    assert note == (
        "The drift is too high, but the bot cannot trade."
        " MSFT: The difference is less than one share."
        " AAPL: The difference is less than one share."
    )
    assert (await read_bot(connection, bot_id))["note"] == note
    [run] = await read_runs(connection, bot_id)
    assert run["skipped"] == {
        "AAPL": "The difference is less than one share",
        "MSFT": "The difference is less than one share",
    }


async def test_waits_for_the_market(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    broker.cash = Decimal(0)
    broker.positions = {"TSLA": Decimal(200)}
    bot_id = await add_bot(connection, user_id)
    broker.market_is_open = False
    assert await check_account(connection, user_id, NOW) == MARKET_CLOSED
    assert await read_runs(connection, bot_id) == []
    assert (await read_bot(connection, bot_id))["note"] == MARKET_CLOSED

    # The bot is still due
    broker.market_is_open = True
    assert await check_account(connection, user_id, NOW + MINUTE) is None
    assert (await read_bot(connection, bot_id))["note"] is None

    # The market closes before the bot can buy
    broker.fill()
    broker.market_is_open = False
    assert await check_account(connection, user_id, NOW + 2 * MINUTE) == MARKET_CLOSED
    broker.market_is_open = True
    await check_account(connection, user_id, NOW + 3 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert run["orders"] == ["sell 200 TSLA filled", "buy 50 AAPL open", "buy 25 MSFT open"]


async def test_finds_an_order_again_after_an_error(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    class LateError(FakeBroker):
        async def send_order(self, order_id: UUID, order: Order) -> None:
            await super().send_order(order_id, order)
            raise BrokerError("The broker does not answer")

    bot_id = await add_bot(connection, user_id)
    broker.__class__ = LateError
    with pytest.raises(BrokerError):
        await check_account(connection, user_id, NOW)
    assert (await read_bot(connection, bot_id))["note"] == "The broker does not answer"
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == ("running", ["buy 50 AAPL open"])

    # The order arrived, so the bot does not send it again
    broker.__class__ = FakeBroker
    broker.fill()
    await check_account(connection, user_id, NOW + MINUTE)
    broker.fill()
    await check_account(connection, user_id, NOW + 2 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == (
        "succeeded",
        ["buy 50 AAPL filled", "buy 25 MSFT filled"],
    )
    assert (await read_bot(connection, bot_id))["note"] is None


async def test_gives_up_an_order_that_never_arrived(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    bot_id = await add_bot(connection, user_id, drift_limit_bps=500)
    broker.problems = {"AAPL": BrokerError("The broker does not answer")}
    with pytest.raises(BrokerError):
        await check_account(connection, user_id, NOW)

    # Maybe it is only late
    broker.problems = {}
    await check_account(connection, user_id, NOW + 59 * SECOND)
    [run] = await read_runs(connection, bot_id)
    assert run["orders"] == ["buy 50 AAPL open"]

    await check_account(connection, user_id, NOW + MINUTE)
    broker.fill()
    await check_account(connection, user_id, NOW + 2 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == (
        "failed",
        ["buy 50 AAPL failed", "buy 25 MSFT filled"],
    )

    # After a break, the drift starts the next run
    await check_account(connection, user_id, NOW + 16 * MINUTE)
    assert len(await read_runs(connection, bot_id)) == 1
    await check_account(connection, user_id, NOW + 17 * MINUTE)
    [_, run] = await read_runs(connection, bot_id)
    assert (run["reason"], run["orders"]) == ("The drift was 50.00 %", ["buy 50 AAPL open"])


async def test_goes_on_with_the_others_when_an_order_is_refused(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    bot_id = await add_bot(connection, user_id)
    broker.problems = {"AAPL": RefusedError("This stock is not for sale")}
    await check_account(connection, user_id, NOW)
    broker.fill()
    await check_account(connection, user_id, NOW + SECOND)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == (
        "failed",
        ["buy 50 AAPL failed", "buy 25 MSFT filled"],
    )
    cursor = await connection.execute(t"SELECT error FROM orders WHERE run_id = {run['id']}")
    errors = [row["error"] for row in await cursor.fetchall()]
    assert sorted(errors, key=str) == [None, "This stock is not for sale"]


async def test_a_paused_bot_only_waits_for_its_orders(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    broker.cash = Decimal(0)
    broker.positions = {"TSLA": Decimal(200)}
    bot_id = await add_bot(connection, user_id)
    await check_account(connection, user_id, NOW)
    await pause_bot(connection, bot_id)
    await check_account(connection, user_id, NOW + MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == ("running", ["sell 200 TSLA open"])

    broker.fill()
    for minutes in (2, 100):
        await check_account(connection, user_id, NOW + minutes * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], run["orders"]) == ("succeeded", ["sell 200 TSLA filled"])


async def test_goes_on_after_a_crash_before_the_first_order(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    bot_id = await add_bot(connection, user_id)
    bot = await find_active_bot(connection, user_id)
    assert bot
    check = Check(connection, broker, bot, NOW)
    await check.make_plan()
    await check.start_run("Test")

    await check_account(connection, user_id, NOW + MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert (run["reason"], run["orders"]) == ("Test", ["buy 50 AAPL open", "buy 25 MSFT open"])


async def test_trades_with_paper_money(connection: Connection, user_id: UUID) -> None:
    bot_id = await add_bot(
        connection, user_id, interval_minutes=None, drift_limit_bps=200, allow_fractional=True
    )
    # The paper broker fills the orders at once, so one check is enough for a run
    await check_account(connection, user_id, NOW)
    [run] = await read_runs(connection, bot_id)
    assert (run["status"], len(run["orders"])) == ("succeeded", 2)

    # The prices move all the time
    for hours in range(1, 200):
        now = NOW + timedelta(hours=hours)
        await check_account(connection, user_id, now)
        assert (await read_bot(connection, bot_id))["drift_bps"] < 200
        account = await PaperBroker(connection, user_id, now).get_account()
        assert account.positions.keys() == {"AAPL", "MSFT"}
    [_, *runs] = await read_runs(connection, bot_id)
    assert runs
    for run in runs:
        assert run["status"] == "succeeded"
        assert run["reason"] == f"The drift was {run['drift_bps'] / 100:.2f} %"

    # The log explains every cent and every share in the account
    cash = START_CASH
    positions: dict[str, Decimal] = defaultdict(Decimal)
    for row in await read_log(connection, user_id):
        sign = 1 if row["side"] == "buy" else -1
        cash -= sign * row["amount"]
        positions[row["symbol"]] += sign * row["filled_quantity"]
    assert (cash, positions) == (account.cash, account.positions)


async def test_logs_orders_when_they_are_done(
    connection: Connection,
    user_id: UUID,
    broker: FakeBroker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    broker.cash = Decimal(0)
    broker.positions = {"TSLA": Decimal(200)}
    broker.problems = {"AAPL": RefusedError("This stock is not for sale")}
    await add_bot(connection, user_id)
    await check_account(connection, user_id, NOW)
    assert await read_log(connection, user_id) == []

    for _ in range(3):
        broker.fill()
        await check_account(connection, user_id, NOW + MINUTE)
    log = await read_log(connection, user_id)
    names = ("side", "symbol", "quantity", "filled_quantity", "price", "amount", "status", "error")
    assert [tuple(row[name] for name in names) for row in log] == [
        ("sell", "TSLA", 200, 200, 50, 10_000, "filled", None),
        ("buy", "AAPL", 50, 0, None, None, "failed", "This stock is not for sale"),
        ("buy", "MSFT", 25, 25, 200, 5_000, "filled", None),
    ]
    for row in log:
        assert (row["bot_name"], row["key_hint"]) == ("My bot", None)
        assert row["reason"] == "The bot was due"
    assert caplog.messages == [
        f"Order {log[0]['id']} of the user {user_id} filled: sell TSLA,"
        " 200 of 200 shares, amount 10000.00, error None",
        f"Order {log[1]['id']} of the user {user_id} failed: buy AAPL,"
        " 0 of 50 shares, amount None, error This stock is not for sale",
        f"Order {log[2]['id']} of the user {user_id} filled: buy MSFT,"
        " 25 of 25 shares, amount 5000.00, error None",
    ]


async def test_logs_the_orders_of_an_account_that_the_user_leaves(
    connection: Connection, user_id: UUID, broker: FakeBroker
) -> None:
    await connect_webull(connection, user_id, KEYS, "my-account")
    await add_bot(connection, user_id)
    await check_account(connection, user_id, NOW)
    await disconnect_webull(connection, user_id)
    log = await read_log(connection, user_id)
    assert [(row["symbol"], row["status"]) for row in log] == [
        ("AAPL", "failed"),
        ("MSFT", "failed"),
    ]
    for row in log:
        assert row["key_hint"] == "-key"
        assert row["error"] == "The user changed the account before this order was done"


async def test_finishes_no_order_without_the_log(
    connection: Connection, user_id: UUID, broker: FakeBroker, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> None:
        raise RuntimeError("The database is full")

    bot_id = await add_bot(connection, user_id)
    await check_account(connection, user_id, NOW)
    broker.fill()
    with monkeypatch.context() as patch:
        patch.setattr(engine, "log_transactions", fail)
        with pytest.raises(RuntimeError):
            await check_account(connection, user_id, NOW + MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert run["orders"] == ["buy 50 AAPL open", "buy 25 MSFT open"]

    await check_account(connection, user_id, NOW + 2 * MINUTE)
    [run] = await read_runs(connection, bot_id)
    assert run["orders"] == ["buy 50 AAPL filled", "buy 25 MSFT filled"]
    assert len(await read_log(connection, user_id)) == 2


async def test_nobody_can_change_the_log(connection: Connection) -> None:
    for query in ("UPDATE transactions SET price = 1", "DELETE FROM transactions"):
        with pytest.raises(InsufficientPrivilege):
            await connection.execute(query)


async def test_starts_a_run_by_hand(connection: Connection, user_id: UUID) -> None:
    bot_id = await add_bot(connection, user_id, interval_minutes=60)
    await check_account(connection, user_id, NOW)
    await check_account(connection, user_id, NOW + 30 * MINUTE, manual=True)
    [_, run] = await read_runs(connection, bot_id)
    assert (run["status"], run["reason"]) == ("succeeded", "Started by hand")
    assert (await read_bot(connection, bot_id))["next_run_at"] == NOW + 90 * MINUTE


async def test_does_nothing_without_a_running_bot(connection: Connection, user_id: UUID) -> None:
    assert await check_account(connection, user_id, NOW) is None
    bot_id = await add_bot(connection, user_id)
    await pause_bot(connection, bot_id)
    assert await check_account(connection, user_id, NOW) is None
    assert (await read_bot(connection, bot_id))["checked_at"] is None


async def test_only_one_task_can_use_an_account(connection: Connection, user_id: UUID) -> None:
    for wait in (True, False):
        with pytest.raises(AccountBusyError):
            async with lock_account(user_id, wait=wait):
                pytest.fail("There are two locks")
        async with lock_account(uuid4(), wait=wait):
            pass
