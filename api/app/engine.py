"""Checks an account, and trades if its bot has a reason to."""

from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from app.accounts import open_broker
from app.bots import Bot, find_active_bot
from app.brokers.base import Broker, BrokerError, OrderState, RefusedError
from app.database import Connection
from app.planner import Order, Plan, make_plan
from app.transactions import log_transactions

# An order that the broker still does not know after this time never arrived
ARRIVAL_TIME = timedelta(minutes=1)
# After a failed run, so that the drift does not start the same run again and again
RETRY_TIME = timedelta(minutes=15)

MARKET_CLOSED = "The stock market is closed"


async def check_account(
    connection: Connection, user_id: UUID, now: datetime, *, manual: bool = False
) -> str | None:
    """Look after the bot of this user that may trade. The connection has to hold the lock.

    Return why the bot could not trade although it should, or None. The page shows this too.
    """
    bot = await find_active_bot(connection, user_id)
    if not bot:
        return None
    try:
        check = Check(connection, await open_broker(connection, user_id, now), bot, now)
        if bot.open_run_id:
            note = await check.continue_run(bot.open_run_id)
        else:
            note = await check.find_run(manual=manual)
    except BrokerError as error:
        await save_note(connection, bot, str(error))
        raise
    await save_note(connection, bot, note)
    return note


async def save_note(connection: Connection, bot: Bot, note: str | None) -> None:
    await connection.execute(t"""
        UPDATE bots SET note = {note} WHERE id = {bot.id} AND note IS DISTINCT FROM {note}
    """)


@dataclass(frozen=True)
class Check:
    """One look at an account. Everything in it happens at the same point in time."""

    connection: Connection
    broker: Broker
    bot: Bot
    now: datetime

    async def make_plan(self, traded: Collection[str] = ()) -> Plan:
        """Compare the account with the targets, and save the result for the page."""
        account = await self.broker.get_account()
        prices = await self.broker.get_prices(self.bot.targets.keys() | account.positions.keys())
        plan = make_plan(self.bot, account, prices, traded)
        allocation = Jsonb([asdict(weight) for weight in plan.allocation])
        await self.connection.execute(t"""
            UPDATE bots SET checked_at = {self.now}, drift_bps = {plan.drift_bps},
                allocation = {allocation}
            WHERE id = {self.bot.id}
        """)
        return plan

    async def find_run(self, *, manual: bool) -> str | None:
        """Start a run if there is a reason for one."""
        bot = self.bot
        plan = await self.make_plan()
        if manual:
            reason = "Started by hand"
        elif bot.next_run_at and bot.next_run_at <= self.now:
            reason = "The bot was due"
        elif (
            bot.drift_limit_bps
            and bot.drift_limit_bps <= plan.drift_bps
            and (not bot.retry_at or bot.retry_at <= self.now)
        ):
            if not plan.orders:
                # A run would change nothing, and the next check would start one again
                problems = [f"{symbol}: {problem}." for symbol, problem in plan.skipped.items()]
                return " ".join(["The drift is too high, but the bot cannot trade.", *problems])
            reason = f"The drift was {plan.drift_bps / 100:.2f} %"
        else:
            return None
        if not self.broker.is_open(self.now):
            # The bot is still due when the market opens
            return MARKET_CLOSED

        run_id = await self.start_run(reason)
        await self.send_orders(run_id, plan.orders)
        return await self.continue_run(run_id)

    async def start_run(self, reason: str) -> UUID:
        run_id = uuid4()
        interval = self.bot.interval_minutes
        next_run_at = self.now + timedelta(minutes=interval) if interval else None
        async with self.connection.transaction():
            # The bot already has the result of this check
            await self.connection.execute(t"""
                INSERT INTO runs (id, bot_id, reason, drift_bps, allocation, started_at)
                SELECT {run_id}, id, {reason}, drift_bps, allocation, {self.now}
                FROM bots WHERE id = {self.bot.id}
            """)
            await self.connection.execute(t"""
                UPDATE bots SET next_run_at = {next_run_at} WHERE id = {self.bot.id}
            """)
        return run_id

    async def continue_run(self, run_id: UUID) -> str | None:
        """Trade until all is done, or until the run has to wait for the next check.

        This does not need to know what happened before. So it also goes on after a crash.
        """
        while True:
            orders = await self.settle_orders(run_id)
            if "open" in orders.values():
                return None
            failed = "failed" in orders.values()
            if self.bot.status == "paused":
                await self.finish_run(run_id, {}, failed=failed)
                return None
            plan = await self.make_plan(orders.keys())
            if not plan.orders:
                await self.finish_run(run_id, plan.skipped, failed=failed)
                return None
            if not self.broker.is_open(self.now):
                return MARKET_CLOSED
            await self.send_orders(run_id, plan.orders)

    async def send_orders(self, run_id: UUID, orders: Collection[Order]) -> None:
        for order in orders:
            order_id = uuid4()
            # First save it, then send it. After a crash, the broker can say if it has this ID.
            await self.connection.execute(t"""
                INSERT INTO orders (id, run_id, symbol, side, quantity, created_at)
                VALUES (
                    {order_id}, {run_id}, {order.symbol}, {order.side}, {order.quantity}, {self.now}
                )
            """)
            try:
                await self.broker.send_order(order_id, order)
            except RefusedError as error:
                await self.save_state(order_id, OrderState("failed", error=str(error)))

    async def settle_orders(self, run_id: UUID) -> dict[str, str]:
        """Ask the broker about the open orders. Return the status of all orders by symbol."""
        cursor = await self.connection.execute(t"""
            SELECT id, symbol, status, created_at FROM orders WHERE run_id = {run_id}
        """)
        orders: dict[str, str] = {}
        for row in await cursor.fetchall():
            orders[row["symbol"]] = row["status"]
            if row["status"] != "open":
                continue
            state = await self.broker.find_order(row["id"])
            if not state:
                if self.now < row["created_at"] + ARRIVAL_TIME:
                    continue
                state = OrderState("failed", error="The order did not arrive at the broker")
            orders[row["symbol"]] = state.status
            await self.save_state(row["id"], state)
        return orders

    async def save_state(self, order_id: UUID, state: OrderState) -> None:
        async with self.connection.transaction():
            await self.connection.execute(t"""
                UPDATE orders SET status = {state.status}, price = {state.price},
                    filled_quantity = {state.filled_quantity}, error = {state.error}
                WHERE id = {order_id}
            """)
            if state.status != "open":
                await log_transactions(self.connection, [order_id])

    async def finish_run(self, run_id: UUID, skipped: Mapping[str, str], *, failed: bool) -> None:
        status = "failed" if failed else "succeeded"
        retry_at = self.now + RETRY_TIME if failed else None
        async with self.connection.transaction():
            await self.connection.execute(t"""
                UPDATE runs SET status = {status}, skipped = {Jsonb(skipped)},
                    finished_at = {self.now}
                WHERE id = {run_id}
            """)
            await self.connection.execute(t"""
                UPDATE bots SET retry_at = {retry_at} WHERE id = {self.bot.id}
            """)
