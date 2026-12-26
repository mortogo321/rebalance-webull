import random
from decimal import Decimal
from itertools import pairwise

import pytest

from app.planner import FULL, Account, Order, Plan, Strategy, make_plan, to_cents

PRICES = {
    "AAPL": Decimal(200),
    "MSFT": Decimal(400),
    "NVDA": Decimal(125),
    "TSLA": Decimal(250),
}


def strategy(
    targets: dict[str, int],
    *,
    investment: int = 100_000,
    buffer_bps: int = 0,
    minimum: int = 1,
    fractional: bool = False,
) -> Strategy:
    return Strategy(
        targets=targets,
        investment_amount=Decimal(investment),
        cash_buffer_bps=buffer_bps,
        min_order_value=Decimal(minimum),
        allow_fractional=fractional,
    )


def account(cash: int, **positions: str) -> Account:
    quantities = {symbol: Decimal(quantity) for symbol, quantity in positions.items()}
    return Account(Decimal(cash), Decimal(cash), quantities)


def trade(account: Account, orders: list[Order], prices: dict[str, Decimal]) -> Account:
    """Return the account after these orders, like the paper broker does it."""
    cash = account.cash
    positions = dict(account.positions)
    for order in orders:
        value = to_cents(order.quantity * prices[order.symbol])
        held = positions.pop(order.symbol, Decimal(0))
        cash += -value if order.side == "buy" else value
        held += order.quantity if order.side == "buy" else -order.quantity
        assert held >= 0
        if held:
            positions[order.symbol] = held
    return Account(cash, cash, positions)


def test_buys_the_targets() -> None:
    plan = make_plan(strategy({"AAPL": 4000, "MSFT": 3500, "NVDA": 2500}), account(100_000), PRICES)
    assert plan.orders == [
        Order("AAPL", "buy", Decimal(200)),
        # 35,000 are 87.5 shares
        Order("MSFT", "buy", Decimal(87)),
        Order("NVDA", "buy", Decimal(200)),
    ]
    assert plan.drift_bps == 4000


def test_sells_first_and_buys_with_the_next_plan() -> None:
    bot = strategy({"AAPL": 5000, "MSFT": 5000}, investment=1_000_000)
    before = account(0, AAPL="300")

    plan = make_plan(bot, before, PRICES)
    assert plan.orders == [Order("AAPL", "sell", Decimal(150))]
    assert plan.drift_bps == 5000

    after = trade(before, plan.orders, PRICES)
    plan = make_plan(bot, after, PRICES, {"AAPL"})
    assert plan.orders == [Order("MSFT", "buy", Decimal(75))]

    plan = make_plan(bot, trade(after, plan.orders, PRICES), PRICES)
    assert (plan.drift_bps, plan.orders, plan.skipped) == (0, [], {})


def test_never_trades_a_symbol_twice() -> None:
    plan = make_plan(
        strategy({"AAPL": 10_000}), account(0, AAPL="1", TSLA="1"), PRICES, {"AAPL", "TSLA"}
    )
    assert (plan.orders, plan.skipped) == ([], {})


def test_sells_all_of_a_stock_that_is_not_a_target() -> None:
    plan = make_plan(strategy({"AAPL": 10_000}), account(0, AAPL="100", TSLA="40.5"), PRICES)
    assert plan.orders == [Order("TSLA", "sell", Decimal("40.5"))]


def test_trades_parts_of_a_share_only_if_the_bot_may() -> None:
    targets = {"TSLA": 10_000}
    whole = make_plan(strategy(targets), account(1000), PRICES | {"TSLA": Decimal(300)})
    assert whole.orders == [Order("TSLA", "buy", Decimal(3))]
    parts = make_plan(
        strategy(targets, fractional=True), account(1000), PRICES | {"TSLA": Decimal(300)}
    )
    assert parts.orders == [Order("TSLA", "buy", Decimal("3.33333"))]


def test_uses_only_the_investment_amount() -> None:
    bot = strategy({"AAPL": 10_000}, investment=10_000)
    plan = make_plan(bot, account(500_000), PRICES)
    assert plan.orders == [Order("AAPL", "buy", Decimal(50))]
    # The rest of the account does not count as drift
    assert make_plan(bot, account(490_000, AAPL="50"), PRICES).drift_bps == 0


def test_keeps_the_cash_buffer() -> None:
    bot = strategy({"AAPL": 10_000}, buffer_bps=1000)
    plan = make_plan(bot, account(100_000), PRICES)
    assert plan.orders == [Order("AAPL", "buy", Decimal(450))]
    # The buffer is no drift either, or the bot would trade forever
    assert make_plan(bot, account(10_000, AAPL="450"), PRICES).drift_bps == 0


def test_buys_what_is_furthest_below_its_target_first() -> None:
    # The broker does not accept the money from the last sells yet
    waiting = Account(Decimal(10_000), Decimal(6000), {})
    plan = make_plan(strategy({"AAPL": 3000, "MSFT": 2000, "NVDA": 5000}), waiting, PRICES)
    assert plan.orders == [Order("NVDA", "buy", Decimal(40)), Order("AAPL", "buy", Decimal(5))]
    assert plan.skipped == {"MSFT": "There is not enough cash"}


def test_money_that_is_not_ready_changes_no_target() -> None:
    """Otherwise the account looks smaller after a sell, and the bot sells even more."""
    waiting = Account(Decimal(30_000), Decimal(0), {"MSFT": Decimal(75), "NVDA": Decimal(240)})
    plan = make_plan(strategy({"AAPL": 3334, "MSFT": 3333, "NVDA": 3333}), waiting, PRICES)
    assert plan.orders == []
    assert plan.skipped == {"AAPL": "There is not enough cash"}


@pytest.mark.parametrize(
    ("bot", "before", "skipped"),
    [
        # Each of them needs 100 more, but MSFT costs 400 and AAPL 200
        (
            strategy({"AAPL": 5000, "MSFT": 5000}),
            account(200, AAPL="2", MSFT="1"),
            {
                "AAPL": "The difference is less than one share",
                "MSFT": "The difference is less than one share",
            },
        ),
        # Two shares of NVDA are missing, and the cash is just enough
        (
            strategy({"AAPL": 5000, "NVDA": 5000}, minimum=1500),
            account(250, AAPL="50", NVDA="78"),
            {"NVDA": "An order of $250.00 is below the minimum of $1,500.00"},
        ),
        (
            strategy({"AAPL": 10_000}, minimum=100),
            account(50, AAPL="100", TSLA="0.1"),
            {
                "TSLA": "An order of $25.00 is below the minimum of $100.00",
                "AAPL": "There is not enough cash",
            },
        ),
        (strategy({"MSFT": 10_000}), account(0), {"MSFT": "There is not enough cash"}),
    ],
)
def test_says_why_it_does_not_trade(
    bot: Strategy, before: Account, skipped: dict[str, str]
) -> None:
    plan = make_plan(bot, before, PRICES)
    assert plan.orders == []
    assert plan.skipped == skipped


def random_case(seed: int) -> tuple[Strategy, Account, dict[str, Decimal]]:
    numbers = random.Random(seed)  # noqa: S311
    symbols = [f"S{number}" for number in range(25)]
    prices = {symbol: Decimal(numbers.randint(100, 90_000)) / 100 for symbol in symbols}
    chosen = numbers.sample(symbols, numbers.randint(1, 20))
    # Points between 0 and 100 %. The distances between them are the weights.
    points = [0, *sorted(numbers.sample(range(1, FULL), len(chosen) - 1)), FULL]
    weights = [end - start for start, end in pairwise(points)]
    bot = Strategy(
        targets=dict(zip(chosen, weights, strict=True)),
        investment_amount=Decimal(numbers.choice([500, 20_000, 1_000_000])),
        cash_buffer_bps=numbers.choice([0, 100, 5000]),
        min_order_value=Decimal(numbers.choice([0, 10])),
        allow_fractional=numbers.random() < 0.5,
    )
    cash = Decimal(numbers.randint(0, 10_000_000)) / 100
    held = {
        symbol: Decimal(numbers.randint(1, 10_000_000)) / 100_000
        for symbol in numbers.sample(symbols, numbers.randint(0, 10))
    }
    return bot, Account(cash, cash, held), prices


@pytest.mark.parametrize("seed", range(300))
def test_a_whole_run_with_random_numbers(seed: int) -> None:
    bot, state, prices = random_case(seed)
    traded: set[str] = set()
    plan: Plan = make_plan(bot, state, prices)
    while plan.orders:
        symbols = {order.symbol for order in plan.orders}
        assert len(symbols) == len(plan.orders)
        assert not symbols & traded
        assert len({order.side for order in plan.orders}) == 1
        for order in plan.orders:
            assert to_cents(order.quantity * prices[order.symbol]) >= bot.min_order_value
        after = trade(state, plan.orders, prices)

        if plan.orders[0].side == "buy":
            total = state.cash + sum(weight.value for weight in plan.allocation)
            reserve = min(total, bot.investment_amount) * bot.cash_buffer_bps / FULL
            assert after.cash >= reserve
        state = after
        traded |= symbols
        plan = make_plan(bot, state, prices, traded)

    wrong = {weight.symbol for weight in plan.allocation if weight.weight_bps != weight.target_bps}
    # The history explains each weight that is still not right
    assert plan.skipped.keys() == wrong - traded
    if bot.allow_fractional and not bot.min_order_value:
        assert plan.drift_bps <= 1
