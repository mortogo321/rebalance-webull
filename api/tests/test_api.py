from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
import jwt
import pytest

from app.database import Connection, lock_account, pool
from app.engine import check_account
from app.main import app
from app.scheduler import check_all_accounts
from app.settings import settings
from tests.fake_webull import FakeWebull, error

pytestmark = pytest.mark.anyio

SECRET = settings.JWT_SECRET.get_secret_value()
BOT = {
    "name": "My bot",
    "targets": [{"symbol": "aapl", "weight_bps": 6000}, {"symbol": "MSFT", "weight_bps": 4000}],
    "investment_amount": "10000.50",
    "interval_minutes": 60,
    "min_order_value": "1",
    "cash_buffer_bps": 100,
    "allow_fractional": True,
}
KEYS = {"app_key": "my-app-key", "app_secret": "my-app-secret"}


def new_token(secret: str = SECRET, algorithm: str = "HS256", **changes: Any) -> str:
    """Return a token like GoTrue makes it."""
    claims = {
        "sub": str(uuid4()),
        "aud": "authenticated",
        "role": "authenticated",
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    claims = {name: value for name, value in (claims | changes).items() if value is not None}
    return jwt.encode(claims, secret, algorithm)


@pytest.fixture
async def guest(user_id: UUID) -> AsyncIterator[httpx2.AsyncClient]:
    """Somebody who is not logged in."""
    transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url="http://api") as guest:
        yield guest


@pytest.fixture
def client(guest: httpx2.AsyncClient, user_id: UUID) -> httpx2.AsyncClient:
    """The new user after the login."""
    guest.headers["Authorization"] = f"Bearer {new_token(sub=str(user_id))}"
    return guest


async def create_bot(client: httpx2.AsyncClient, **changes: Any) -> str:
    response = await client.post("/bots", json=BOT | changes)
    assert response.status_code == 201, response.text
    return f"/bots/{response.json()['id']}"


async def expect(response: httpx2.Response, status: int, detail: str) -> None:
    assert (response.status_code, response.json()) == (status, {"detail": detail})


async def read_bots(user_id: UUID) -> list[dict[str, Any]]:
    async with pool.connection() as connection:
        cursor = await connection.execute(t"""
            SELECT *, (SELECT count(*) FROM runs WHERE bot_id = bots.id) AS runs
            FROM bots WHERE user_id = {user_id} ORDER BY name
        """)
        return await cursor.fetchall()


async def test_health_needs_no_login(guest: httpx2.AsyncClient) -> None:
    assert (await guest.get("/health")).json() == {"status": "ok"}


@pytest.mark.parametrize(
    "header",
    [
        None,
        "Basic abc",
        "Bearer abc",
        f"Bearer {new_token(secret='x' * 32)}",
        f"Bearer {new_token(secret='', algorithm='none')}",
        f"Bearer {new_token(aud='somebody else')}",
        f"Bearer {new_token(exp=datetime.now(UTC) - timedelta(seconds=1))}",
        f"Bearer {new_token(exp=None)}",
        f"Bearer {new_token(sub=None)}",
        f"Bearer {new_token(sub='no uuid')}",
    ],
)
async def test_needs_a_valid_token(guest: httpx2.AsyncClient, header: str | None) -> None:
    headers = {"Authorization": header} if header else {}
    response = await guest.get("/account", headers=headers)
    assert response.status_code == 401
    assert isinstance(response.json()["detail"], str)


async def test_a_bot_from_start_to_end(client: httpx2.AsyncClient, user_id: UUID) -> None:
    empty = {"total": "100000", "cash": "100000", "positions": []}
    assert (await client.get("/account")).json() == empty

    bot = await create_bot(client)
    await check_all_accounts()
    # It is still paused
    assert (await client.get("/account")).json() == empty

    assert (await client.post(f"{bot}/start")).status_code == 204
    await check_all_accounts()
    account = (await client.get("/account")).json()
    assert [position["symbol"] for position in account["positions"]] == ["AAPL", "MSFT"]
    assert 90_000 < float(account["cash"]) < 90_200

    await expect(await client.put(bot, json=BOT), 409, "Pause the bot first")
    await expect(await client.delete(bot), 409, "Pause the bot first")
    # A second click changes nothing
    [before] = await read_bots(user_id)
    assert (await client.post(f"{bot}/start")).status_code == 204
    assert await read_bots(user_id) == [before]

    assert (await client.post(f"{bot}/rebalance")).status_code == 204
    [row] = await read_bots(user_id)
    assert row["runs"] == 2
    assert (await client.post(f"{bot}/pause")).status_code == 204
    await expect(await client.post(f"{bot}/rebalance"), 409, "Start the bot first")

    change = {"name": " New name ", "targets": [{"symbol": "NVDA", "weight_bps": 10_000}]}
    assert (await client.put(bot, json=BOT | change)).status_code == 204
    [row] = await read_bots(user_id)
    assert (row["name"], row["status"], row["checked_at"]) == ("New name", "paused", None)
    assert (await client.post(f"{bot}/start")).status_code == 204
    await check_all_accounts()
    account = (await client.get("/account")).json()
    assert [position["symbol"] for position in account["positions"]] == ["NVDA"]

    assert (await client.post(f"{bot}/pause")).status_code == 204
    assert (await client.delete(bot)).status_code == 204
    assert await read_bots(user_id) == []
    await expect(await client.delete(bot), 404, "There is no such bot")
    # The stocks are still there
    assert len((await client.get("/account")).json()["positions"]) == 1
    # So is the log, with the name that the bot had at that time
    async with pool.connection() as connection:
        cursor = await connection.execute(t"""
            SELECT DISTINCT bot_name FROM transactions WHERE user_id = {user_id} ORDER BY bot_name
        """)
        assert [row["bot_name"] for row in await cursor.fetchall()] == ["My bot", "New name"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", ""),
        ("DELETE", ""),
        ("POST", "/start"),
        ("POST", "/pause"),
        ("POST", "/rebalance"),
    ],
)
async def test_nobody_can_use_the_bot_of_another_user(
    client: httpx2.AsyncClient, user_id: UUID, method: str, path: str
) -> None:
    bot = await create_bot(client)
    before = await read_bots(user_id)
    headers = {"Authorization": f"Bearer {new_token()}"}
    response = await client.request(method, bot + path, headers=headers, json=BOT)
    await expect(response, 404, "There is no such bot")
    assert await read_bots(user_id) == before


async def test_only_one_bot_can_run(client: httpx2.AsyncClient) -> None:
    first = await create_bot(client)
    await expect(await client.post("/bots", json=BOT), 409, "You already have a bot with this name")
    second = await create_bot(client, name="Another bot")
    assert (await client.post(f"{first}/start")).status_code == 204
    await expect(
        await client.post(f"{second}/start"),
        409,
        "Another bot is running. Pause it first, because both use the same account.",
    )
    assert (await client.post(f"{first}/pause")).status_code == 204
    assert (await client.post(f"{second}/start")).status_code == 204


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ({"name": "  "}, "name: String should have at least 1 character"),
        ({"targets": []}, "targets: List should have at least 1 item after validation, not 0"),
        (
            {"targets": [{"symbol": "AAPL", "weight_bps": 9999}]},
            "The weights have to add up to 100 %",
        ),
        (
            {"targets": [{"symbol": symbol, "weight_bps": 5000} for symbol in ("AAPL", "aapl")]},
            "Each stock can only be there once",
        ),
        (
            {"targets": [{"symbol": "../x", "weight_bps": 10_000}]},
            "targets 0 symbol: String should match pattern '^[A-Za-z][A-Za-z0-9.-]{0,9}$'",
        ),
        ({"interval_minutes": None}, "The bot needs an interval, a drift limit, or both"),
        (
            {"investment_amount": "NaN"},
            "investment_amount: Input should be a finite number",
        ),
        (
            {"investment_amount": "1000.001"},
            "investment_amount: Decimal input should have no more than 2 decimal places",
        ),
    ],
)
async def test_explains_what_is_wrong_with_a_bot(
    client: httpx2.AsyncClient, change: dict[str, Any], detail: str
) -> None:
    await expect(await client.post("/bots", json=BOT | change), 422, detail)


async def test_an_id_has_to_be_an_id(client: httpx2.AsyncClient) -> None:
    response = await client.post("/bots/..%2Faccount/start")
    assert response.status_code == 404
    response = await client.post("/bots/1/start")
    assert response.status_code == 422
    assert response.json()["detail"].startswith("bot_id: Input should be a valid UUID")


async def test_waits_for_the_bot(client: httpx2.AsyncClient, user_id: UUID) -> None:
    bot = await create_bot(client)
    async with lock_account(user_id):
        await expect(
            await client.post(f"{bot}/start"),
            409,
            "The bot is trading right now. Please try again in a few seconds.",
        )


async def test_uses_a_webull_account(
    client: httpx2.AsyncClient, user_id: UUID, fake: FakeWebull
) -> None:
    fake.answers |= {
        "/trading/assets/balances/get": {
            "account_currency_assets": [
                {"currency": "USD", "cash_balance": "250.5", "buying_power": "250.5"}
            ]
        },
        "/trading/assets/positions/list": [
            {"symbol": "SPY", "instrument_type": "EQUITY", "currency": "USD", "quantity": "2"}
        ],
        "/market-data/stocks/snapshots/list": [{"symbol": "SPY", "price": "560.125"}],
    }
    assert (await client.get("/connection")).json() is None
    bot = await create_bot(client)
    await client.post(f"{bot}/start")
    await check_all_accounts()

    assert (await client.put("/connection", json=KEYS)).status_code == 204
    connection = (await client.get("/connection")).json()
    assert connection.keys() == {"key_hint", "connected_at"}
    assert connection["key_hint"] == "-key"
    assert (await client.get("/account")).json() == {
        "total": "1370.75",
        "cash": "250.5",
        "positions": [{"symbol": "SPY", "quantity": "2", "price": "560.125", "value": "1120.25"}],
    }
    # The bot was made for the other account
    [row] = await read_bots(user_id)
    assert (row["status"], row["next_run_at"], row["allocation"]) == ("paused", None, None)

    # Two bots would undo the trades of each other
    headers = {"Authorization": f"Bearer {new_token()}"}
    await expect(
        await client.put("/connection", json=KEYS, headers=headers),
        409,
        "Another user is connected to this Webull account",
    )

    assert (await client.delete("/connection")).status_code == 204
    assert (await client.get("/connection")).json() is None
    account = (await client.get("/account")).json()
    assert [position["symbol"] for position in account["positions"]] == ["AAPL", "MSFT"]


async def test_saves_only_keys_that_work(client: httpx2.AsyncClient, fake: FakeWebull) -> None:
    fake.answers["/trading/accounts/list"] = error(401, "Header x-signature is invalid.")
    response = await client.put("/connection", json=KEYS)
    await expect(response, 502, "Webull does not accept the keys: Header x-signature is invalid.")
    assert (await client.get("/connection")).json() is None


async def test_never_repeats_a_secret(client: httpx2.AsyncClient) -> None:
    response = await client.put("/connection", json=KEYS | {"app_secret": ["my-app-secret"]})
    await expect(response, 422, "app_secret: Input should be a valid string")


async def test_encrypts_the_keys(
    client: httpx2.AsyncClient, user_id: UUID, fake: FakeWebull
) -> None:
    await client.put("/connection", json=KEYS)
    async with pool.connection() as connection:
        cursor = await connection.execute("SELECT encrypted_keys FROM private.webull_accounts")
        [row] = await cursor.fetchall()
        assert b"my-app" not in row["encrypted_keys"]

        # The keys of somebody else do not work either
        other_id = uuid4()
        await connection.execute(t"UPDATE private.webull_accounts SET user_id = {other_id}")
    headers = {"Authorization": f"Bearer {new_token(sub=str(other_id))}"}
    await expect(
        await client.get("/account", headers=headers),
        502,
        "The Webull keys cannot be decrypted. Please connect the account again.",
    )


async def test_hides_the_reason_of_an_unknown_error(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.main.read_account", None)
    await expect(await client.get("/account"), 500, "Something went wrong. Please try again later.")


async def test_one_account_does_not_stop_the_others(
    client: httpx2.AsyncClient,
    user_id: UUID,
    fake: FakeWebull,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    users = {name: uuid4() for name in ("works", "busy", "webull", "bug")}
    for user in users.values():
        client.headers["Authorization"] = f"Bearer {new_token(sub=str(user))}"
        if user == users["webull"]:
            await client.put("/connection", json=KEYS)
        bot = await create_bot(client)
        await client.post(f"{bot}/start")
    fake.answers["/trading/assets/balances/get"] = error(500, "Out of order")

    async def check(connection: Connection, user: UUID, now: datetime) -> str | None:
        if user == users["bug"]:
            raise RuntimeError("This is a bug")
        return await check_account(connection, user, now)

    monkeypatch.setattr("app.scheduler.check_account", check)
    async with lock_account(users["busy"]):
        await check_all_accounts()

    rows = {name: (await read_bots(user))[0] for name, user in users.items()}
    assert {name: row["runs"] for name, row in rows.items()} == {
        "works": 1,
        "busy": 0,
        "webull": 0,
        "bug": 0,
    }
    problem = "Webull does not accept the request: Out of order"
    assert rows["webull"]["note"] == problem
    assert f"Could not check the account of the user {users['webull']}: {problem}" in caplog.text
    assert "This is a bug" in caplog.text
    assert str(users["busy"]) not in caplog.text
