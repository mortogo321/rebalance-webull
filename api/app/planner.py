"""Compares an account with the targets of a bot, and finds the orders that it needs.

There is no database, broker or clock in here, so the tests can try every case.
All weights are in basis points (bps): 100 bps are 1 %.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Literal

ZERO = Decimal(0)
CENT = Decimal("0.01")
# 100 %
FULL = 10_000


@dataclass(frozen=True, kw_only=True)
class Strategy:
    # Symbol -> weight. Together they are 100 %.
    targets: dict[str, int]
    # The bot never has more than this in stocks
    investment_amount: Decimal
    # This part of the money always stays in cash
    cash_buffer_bps: int
    min_order_value: Decimal
    allow_fractional: bool


@dataclass(frozen=True)
class Account:
    cash: Decimal
    # What the broker accepts for new orders. After a sell, this can be less than the cash.
    buying_power: Decimal
    # Symbol -> number of shares
    positions: dict[str, Decimal]


@dataclass(frozen=True)
class Weight:
    symbol: str
    quantity: Decimal
    price: Decimal
    value: Decimal
    weight_bps: int
    target_bps: int


@dataclass(frozen=True)
class Order:
    symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal


@dataclass(frozen=True)
class Plan:
    allocation: list[Weight]
    # The biggest distance between a weight and its target
    drift_bps: int
    orders: list[Order]
    # Symbol -> why it gets no order, although its weight is not right
    skipped: dict[str, str]


def to_cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def make_plan(
    strategy: Strategy,
    account: Account,
    prices: Mapping[str, Decimal],
    traded: Collection[str] = (),
) -> Plan:
    """Find the next orders: the sells, or the buys if there is nothing to sell.

    The buys need the money from the sells, and nobody knows before how much that will be. So a
    run sends the sells, and then makes a new plan. It never trades a symbol twice: `traded` are
    those that already had their order.
    """
    symbols = strategy.targets.keys() | account.positions.keys()
    quantities = {symbol: account.positions.get(symbol, ZERO) for symbol in symbols}
    values = {symbol: to_cents(quantities[symbol] * prices[symbol]) for symbol in symbols}

    # The bot may use this much of the account, and the reserve stays in cash
    managed = min(strategy.investment_amount, max(account.cash + sum(values.values()), ZERO))
    reserve = managed * strategy.cash_buffer_bps / FULL
    invested = managed - reserve

    allocation = [
        Weight(
            symbol=symbol,
            quantity=quantities[symbol],
            price=prices[symbol],
            value=values[symbol],
            weight_bps=round(values[symbol] * FULL / invested) if invested else 0,
            target_bps=strategy.targets.get(symbol, 0),
        )
        for symbol in symbols
    ]
    allocation.sort(key=lambda weight: (-weight.target_bps, weight.symbol))
    drift_bps = max(
        (abs(weight.weight_bps - weight.target_bps) for weight in allocation), default=0
    )

    step = Decimal("0.00001") if strategy.allow_fractional else Decimal(1)
    orders: list[Order] = []
    skipped: dict[str, str] = {}

    def find_problem(quantity: Decimal, price: Decimal) -> str | None:
        value = to_cents(quantity * price)
        if not quantity:
            return "The difference is less than one share"
        if value < strategy.min_order_value:
            minimum = strategy.min_order_value
            return f"An order of ${value:,.2f} is below the minimum of ${minimum:,.2f}"
        return None

    for weight in allocation:
        if weight.weight_bps <= weight.target_bps or weight.symbol in traded:
            continue
        if weight.target_bps:
            surplus = weight.value - invested * weight.target_bps / FULL
            quantity = (surplus / weight.price).quantize(step, ROUND_DOWN)
        else:
            # Everything, also a part of a share
            quantity = weight.quantity
        problem = find_problem(quantity, weight.price)
        if problem:
            skipped[weight.symbol] = problem
        else:
            orders.append(Order(weight.symbol, "sell", quantity))
    if orders:
        return Plan(allocation, drift_bps, orders, skipped)

    budget = max(account.buying_power - reserve, ZERO).quantize(CENT, ROUND_DOWN)
    # If there is not enough for all of them, it is for those that are the furthest below
    for weight in sorted(allocation, key=lambda weight: weight.weight_bps - weight.target_bps):
        if weight.weight_bps >= weight.target_bps or weight.symbol in traded:
            continue
        missing = invested * weight.target_bps / FULL - weight.value
        quantity = (min(missing, budget) / weight.price).quantize(step, ROUND_DOWN)
        problem = find_problem(quantity, weight.price)
        if problem:
            short_of_cash = budget < missing or not budget
            skipped[weight.symbol] = "There is not enough cash" if short_of_cash else problem
        else:
            orders.append(Order(weight.symbol, "buy", quantity))
            budget -= to_cents(quantity * weight.price)
    return Plan(allocation, drift_bps, orders, skipped)
