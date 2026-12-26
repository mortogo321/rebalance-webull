"""The bots in the database, and what users may change."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import HTTPException, status
from psycopg.rows import class_row
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.database import Connection
from app.planner import FULL, Strategy

Money = Annotated[Decimal, Field(ge=0, le=1_000_000_000, decimal_places=2)]


class Target(BaseModel):
    symbol: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9.-]{0,9}$", to_upper=True)
    ]
    weight_bps: Annotated[int, Field(ge=1, le=FULL)]


class BotInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    targets: Annotated[list[Target], Field(min_length=1, max_length=20)]
    investment_amount: Annotated[Money, Field(ge=100)]
    # Between 5 minutes and a year
    interval_minutes: Annotated[int | None, Field(ge=5, le=525_600)] = None
    drift_limit_bps: Annotated[int | None, Field(ge=10, le=FULL)] = None
    min_order_value: Money
    cash_buffer_bps: Annotated[int, Field(ge=0, le=5000)]
    allow_fractional: bool

    @model_validator(mode="after")
    def check(self) -> Self:
        if len({target.symbol for target in self.targets}) < len(self.targets):
            raise ValueError("Each stock can only be there once")
        if sum(target.weight_bps for target in self.targets) != FULL:
            raise ValueError("The weights have to add up to 100 %")
        if self.interval_minutes is None and self.drift_limit_bps is None:
            raise ValueError("The bot needs an interval, a drift limit, or both")
        return self


@dataclass(frozen=True, kw_only=True)
class Bot(Strategy):
    id: UUID
    status: Literal["paused", "running"]
    interval_minutes: int | None
    drift_limit_bps: int | None
    next_run_at: datetime | None
    retry_at: datetime | None
    # The run that still waits for its orders
    open_run_id: UUID | None


async def find_bots(connection: Connection, user_id: UUID) -> list[Bot]:
    async with connection.cursor(row_factory=class_row(Bot)) as cursor:
        await cursor.execute(t"""
            SELECT bots.id, bots.status, investment_amount, interval_minutes, drift_limit_bps,
                min_order_value, cash_buffer_bps, allow_fractional, next_run_at, retry_at,
                runs.id AS open_run_id, (
                    SELECT jsonb_object_agg(symbol, weight_bps)
                    FROM bot_targets WHERE bot_id = bots.id
                ) AS targets
            FROM bots LEFT JOIN runs ON runs.bot_id = bots.id AND runs.status = 'running'
            WHERE user_id = {user_id}
        """)
        return await cursor.fetchall()


async def find_active_bot(connection: Connection, user_id: UUID) -> Bot | None:
    """Return the bot that may trade. It is the one with the open run, also if it is paused now."""
    bots = await find_bots(connection, user_id)
    waiting = [bot for bot in bots if bot.open_run_id]
    running = [bot for bot in bots if bot.status == "running"]
    return next(iter(waiting + running), None)


async def get_bot(connection: Connection, user_id: UUID, bot_id: UUID) -> Bot:
    """Return the bot, or answer 404. This does not tell if another user has a bot with this ID."""
    for bot in await find_bots(connection, user_id):
        if bot.id == bot_id:
            return bot
    raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no such bot")


async def get_quiet_bot(connection: Connection, user_id: UUID, bot_id: UUID) -> Bot:
    """Return a bot that does not trade, so that the user can edit or delete it."""
    bot = await get_bot(connection, user_id, bot_id)
    if bot.status == "running":
        raise HTTPException(status.HTTP_409_CONFLICT, "Pause the bot first")
    if bot.open_run_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "The bot still waits for its last orders")
    return bot


async def save_bot(connection: Connection, user_id: UUID, bot_id: UUID, bot: BotInput) -> None:
    """Create the bot, or replace it. Nobody else checks here if it belongs to the user."""
    symbols = [target.symbol for target in bot.targets]
    weights = [target.weight_bps for target in bot.targets]
    async with connection.transaction():
        await connection.execute(t"""
            INSERT INTO bots (
                id, user_id, name, investment_amount, interval_minutes, drift_limit_bps,
                min_order_value, cash_buffer_bps, allow_fractional
            )
            VALUES (
                {bot_id}, {user_id}, {bot.name}, {bot.investment_amount}, {bot.interval_minutes},
                {bot.drift_limit_bps}, {bot.min_order_value}, {bot.cash_buffer_bps},
                {bot.allow_fractional}
            )
            ON CONFLICT (id) DO UPDATE SET
                name = excluded.name,
                investment_amount = excluded.investment_amount,
                interval_minutes = excluded.interval_minutes,
                drift_limit_bps = excluded.drift_limit_bps,
                min_order_value = excluded.min_order_value,
                cash_buffer_bps = excluded.cash_buffer_bps,
                allow_fractional = excluded.allow_fractional,
                -- The last check was for the old targets
                checked_at = NULL, drift_bps = NULL, allocation = NULL, note = NULL
        """)
        await connection.execute(t"DELETE FROM bot_targets WHERE bot_id = {bot_id}")
        await connection.execute(t"""
            INSERT INTO bot_targets (bot_id, symbol, weight_bps)
            SELECT {bot_id}, * FROM unnest({symbols}::text[], {weights}::integer[])
        """)


async def start_bot(connection: Connection, bot_id: UUID, now: datetime) -> None:
    """Let the bot trade. It is due at once, also if it only has a drift limit."""
    await connection.execute(t"""
        UPDATE bots SET status = 'running', next_run_at = {now}, retry_at = NULL
        WHERE id = {bot_id}
    """)


async def pause_bot(connection: Connection, bot_id: UUID) -> None:
    """Send no more orders. A run that is open still waits for the orders that it has."""
    await connection.execute(t"""
        UPDATE bots SET status = 'paused', next_run_at = NULL, note = NULL WHERE id = {bot_id}
    """)
