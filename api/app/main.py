import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from app.accounts import (
    AccountInfo,
    WebullConnection,
    connect_webull,
    disconnect_webull,
    find_connection,
    read_account,
)
from app.auth import UserId
from app.bots import (
    BotInput,
    find_active_bot,
    get_bot,
    get_quiet_bot,
    pause_bot,
    save_bot,
    start_bot,
)
from app.brokers import webull
from app.brokers.base import BrokerError
from app.brokers.webull import WebullKeys, find_account_id
from app.database import AccountBusyError, lock_account, pool
from app.engine import check_account
from app.scheduler import run_scheduler
from app.settings import settings

logging.basicConfig(level=settings.LOG_LEVEL, format="%(levelname)s:     %(message)s")
# It writes every URL into the log, and some contain the number of a Webull account
logging.getLogger("httpx2").setLevel(logging.WARNING)

# The rules of the tables that a user can break, and what to say then
DUPLICATES = {
    "bots_user_id_name_key": "You already have a bot with this name",
    "one_running_bot": "Another bot is running. Pause it first, because both use the same account.",
    "webull_accounts_account_id_key": "Another user is connected to this Webull account",
}


class NewBot(BaseModel):
    id: UUID


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with pool, webull.client, asyncio.TaskGroup() as tasks:
        scheduler = tasks.create_task(run_scheduler())
        yield
        # This can stop it in the middle of a run. The next start goes on there.
        scheduler.cancel()


app = FastAPI(title="Rebalance Webull", version="2.0.0", lifespan=lifespan)


# The page shows the `detail` of each error, so it is always a text


def answer_error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code)


@app.exception_handler(RequestValidationError)
async def handle_wrong_input(_request: Request, error: RequestValidationError) -> JSONResponse:
    """Name the first problem, but never the input: it can be a secret."""
    problem = error.errors()[0]
    if problem["type"] == "value_error":
        detail = str(problem["ctx"]["error"])
    else:
        # Without the first part, which only says that it is in the body
        place = " ".join(str(part) for part in problem["loc"][1:])
        detail = f"{place}: {problem['msg']}"
    return answer_error(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


@app.exception_handler(UniqueViolation)
async def handle_duplicate(_request: Request, error: UniqueViolation) -> JSONResponse:
    return answer_error(status.HTTP_409_CONFLICT, DUPLICATES[error.diag.constraint_name or ""])


@app.exception_handler(AccountBusyError)
async def handle_busy(_request: Request, _error: AccountBusyError) -> JSONResponse:
    detail = "The bot is trading right now. Please try again in a few seconds."
    return answer_error(status.HTTP_409_CONFLICT, detail)


@app.exception_handler(BrokerError)
async def handle_broker_error(_request: Request, error: BrokerError) -> JSONResponse:
    return answer_error(status.HTTP_502_BAD_GATEWAY, str(error))


@app.exception_handler(Exception)
async def handle_error(_request: Request, _error: Exception) -> JSONResponse:
    """The log has the real reason."""
    detail = "Something went wrong. Please try again later."
    return answer_error(status.HTTP_500_INTERNAL_SERVER_ERROR, detail)


@app.get("/health")
async def health() -> dict[str, str]:
    """Show that the API is running."""
    return {"status": "ok"}


@app.get("/account")
async def get_account(user_id: UserId) -> AccountInfo:
    """Ask the broker what is in the account right now."""
    async with pool.connection() as connection:
        return await read_account(connection, user_id, datetime.now(UTC))


@app.get("/connection")
async def get_connection(user_id: UserId) -> WebullConnection | None:
    """Return null if the user trades with paper money."""
    async with pool.connection() as connection:
        return await find_connection(connection, user_id)


@app.put("/connection", status_code=status.HTTP_204_NO_CONTENT)
async def connect(keys: WebullKeys, user_id: UserId) -> None:
    """Trade in the test account of these keys from now on. This pauses all bots."""
    # Webull can take some seconds, so the bots do not have to wait for this part
    account_id = await find_account_id(keys)
    async with lock_account(user_id) as connection:
        await connect_webull(connection, user_id, keys, account_id)


@app.delete("/connection", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(user_id: UserId) -> None:
    """Delete the keys, and go back to paper money. This pauses all bots."""
    async with lock_account(user_id) as connection:
        await disconnect_webull(connection, user_id)


@app.post("/bots", status_code=status.HTTP_201_CREATED)
async def create_bot(bot: BotInput, user_id: UserId) -> NewBot:
    """Create a bot. It is paused, so it does not trade yet."""
    bot_id = uuid4()
    async with pool.connection() as connection:
        await save_bot(connection, user_id, bot_id, bot)
    return NewBot(id=bot_id)


@app.put("/bots/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def edit_bot(bot_id: UUID, bot: BotInput, user_id: UserId) -> None:
    async with lock_account(user_id) as connection:
        await get_quiet_bot(connection, user_id, bot_id)
        await save_bot(connection, user_id, bot_id, bot)


@app.delete("/bots/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot(bot_id: UUID, user_id: UserId) -> None:
    """Delete the bot and its runs. The stocks stay in the account, and the log stays too."""
    async with lock_account(user_id) as connection:
        await get_quiet_bot(connection, user_id, bot_id)
        await connection.execute(t"DELETE FROM bots WHERE id = {bot_id}")


@app.post("/bots/{bot_id}/start", status_code=status.HTTP_204_NO_CONTENT)
async def start(bot_id: UUID, user_id: UserId) -> None:
    """Let the bot trade. Its first run comes with the next check."""
    async with lock_account(user_id) as connection:
        bot = await get_bot(connection, user_id, bot_id)
        if bot.status == "paused":
            await start_bot(connection, bot_id, datetime.now(UTC))


@app.post("/bots/{bot_id}/pause", status_code=status.HTTP_204_NO_CONTENT)
async def pause(bot_id: UUID, user_id: UserId) -> None:
    """Send no more orders. The bot still waits for those that the broker already has."""
    async with lock_account(user_id) as connection:
        await get_bot(connection, user_id, bot_id)
        await pause_bot(connection, bot_id)


@app.post("/bots/{bot_id}/rebalance", status_code=status.HTTP_204_NO_CONTENT)
async def rebalance(bot_id: UUID, user_id: UserId) -> None:
    """Start a run now, whatever the drift is."""
    async with lock_account(user_id) as connection:
        bot = await get_bot(connection, user_id, bot_id)
        if bot.status == "paused":
            raise HTTPException(status.HTTP_409_CONFLICT, "Start the bot first")
        # This can also be a run of a bot that the user paused
        active_bot = await find_active_bot(connection, user_id)
        if active_bot and active_bot.open_run_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "There still are orders from another run")
        problem = await check_account(connection, user_id, datetime.now(UTC), manual=True)
    if problem:
        raise HTTPException(status.HTTP_409_CONFLICT, problem)
