# Rebalance Webull

[![CI](https://github.com/mortogo321/rebalance-webull/actions/workflows/ci.yml/badge.svg)](https://github.com/mortogo321/rebalance-webull/actions/workflows/ci.yml)
[![Python 3.15](https://img.shields.io/badge/python-3.15-blue.svg)](https://www.python.org/downloads/)
[![Next.js 16](https://img.shields.io/badge/next.js-16-black.svg)](https://nextjs.org/)
[![PostgreSQL 19](https://img.shields.io/badge/postgresql-19-336791.svg)](https://www.postgresql.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Bots that keep a stock portfolio at its target weights. You say how much of each stock you want, and
a bot buys and sells until the account looks like that, again and again.

The bots trade with paper money, or in a test account at Webull Thailand. They cannot trade with
real money.

Built with FastAPI, Next.js, PostgreSQL, and two parts of Supabase: GoTrue for the logins, and
PostgREST for the reads.

## Architecture

```mermaid
flowchart LR
    browser(["Browser"]) -->|":3000"| web["Next.js<br>pages and forms"]
    web -->|logins and reads| gateway["nginx"]
    web -->|changes| api["FastAPI<br>changes the bots, and trades"]
    gateway --> auth["GoTrue<br>logins"]
    gateway --> rest["PostgREST<br>reads"]
    auth --> db[("PostgreSQL")]
    rest --> db
    api --> db
    api --> webull["Webull<br>test system"]
```

- **One address:** the browser only talks to Next.js. It keeps the session in a cookie that scripts
  cannot read, and the server of the page shows it to the other services.
- **Reads:** PostgREST serves the bots, runs and transactions from the database. Row level security
  in PostgreSQL shows users only their own.
- **Changes:** only the API can write. It takes the user from the token, never from the request. For
  the bot of another user, it says that there is no such bot.
- **Trading:** the API checks the accounts of all running bots every 15 seconds. A lock in
  PostgreSQL lets only one task at a time trade for a user, also if several servers run the API.
- **The orders:** [planner.py](api/app/planner.py) compares an account with the targets, and finds
  the orders. It knows no database, broker or clock, so the tests can try every case.

## Quick start

Needs Docker 25 or newer with Compose, `make` and `openssl`.

```bash
make up      # create the keys, build and start everything
```

Open http://localhost:3000 and sign up. The email address can be made up, because nobody sends
anything to it. Then create a bot, and start it. It has $100,000 of paper money, and buys its stocks
in the next 15 seconds.

`make down` stops everything and keeps the data. The keys and passwords are in `.env`. Keep this
file, because the services cannot open the database without it.

## How a bot trades

A bot has up to 20 stocks, and their target weights add up to 100 %. Its investment is the most that
it uses of the account, and the cash buffer is the part of it that stays in cash.

It trades right after the start, and then at an interval, at a drift limit, or both. The drift is
the biggest distance between the weight of a stock and its target. The button "Rebalance now" starts
a run at any time.

For example, an account has $10,000 in cash, 300 AAPL and 20 MSFT, so $78,000 together. The bot may
use all of it, and keeps 2 % in cash. That leaves $76,440 for the stocks:

| Stock | Price | Before | Target | Order | After |
|---|---:|---:|---:|---|---:|
| AAPL | $200 | 300 shares, 78.49 % | 40 % | Sell 147 | 153 shares, 40.03 % |
| MSFT | $400 | 20 shares, 10.47 % | 35 % | Buy 46 | 66 shares, 34.54 % |
| NVDA | $125 | 0 shares, 0.00 % | 25 % | Buy 152 | 152 shares, 24.86 % |

1. The bot sells first, and waits until the broker has done that.
2. Then it looks at the account again, and buys with the money that is really there. The stock that
   is the furthest below its target comes first.
3. It rounds down to whole shares, or to small parts of a share if you allow that. In one run, it
   trades each stock only once.

The page shows why each run started, its orders, and why a stock got no order.

- **The bot sells all other stocks.** It looks after the whole account, so a stock that is not in
  its list has a target of 0 %.
- **Only one bot per user can run.** All bots of a user share one account, and two of them would
  undo the trades of each other.
- **A crash does no harm.** The API saves each order before it sends it. After a restart, it asks
  the broker what happened to the order, and does not send it again.

## Transaction log

The page "Transactions" lists all orders that are done, also those that failed, with the newest
first. Each one has its time, bot, account and reason, how many shares were traded, the price, the
amount, and what went wrong.

- **It stays.** The log has its own copy of everything, so it does not change when you rename or
  delete a bot. The database only lets the API add rows, and not change or delete them.
- **It is complete.** The API finishes an order and adds it to the log in one database transaction,
  so there is never one without the other. With paper money, the log adds up to exactly the cash and
  the stocks in the account, and a test checks that.

The API also writes a line about each of these orders to its output: `docker compose logs api`.

## Use a Webull test account

1. Get an app key and an app secret for the test environment. The
   [documentation of Webull](https://developer.webull.co.th/apis/docs/sdk) has test accounts that
   everybody can use. Others trade in them too, so their stocks can change at any time.
2. Enter both on the page "Webull". The API tries them, and saves them encrypted (AES-256-GCM).
   After that, the page only shows the last 4 characters of the app key.

This pauses all bots, because the new account has other stocks. Disconnecting deletes the keys, and
goes back to paper money.

- **It has not sent an order to Webull yet.** On 26 December 2026, it read the accounts, the prices
  and old orders of the three public test accounts, and Webull calculated the cost of an order like
  the bot sends it. The rest is only tested with a copy that answers like Webull.
- **Only US stocks and ETFs.** The bot sends market orders from Monday to Friday, 9:30 to 16:00 in
  New York, and waits at all other times.
- **It does not know holidays.** Webull refuses the orders then, so the run fails. The bot tries it
  again at the next interval, or after 15 minutes if the drift is too high.
- **It does not know the fees.** In the test system, they are about 1 % of an order. The normal cash
  buffer of 2 % is enough for them, but without one, Webull can refuse the last order of a run. The
  transaction log does not show them.

## API

All endpoints except the health check need the token of the login service, as
`Authorization: Bearer <token>`. The server of the page adds it.

| Endpoint | What it does |
|---|---|
| `GET /account` | Returns the cash and the stocks that are in the account right now |
| `GET /connection` | Returns the end of the app key and since when it is connected, or `null` with paper money |
| `PUT /connection` | Connects a Webull test account, and pauses all bots |
| `DELETE /connection` | Deletes the Webull keys, and pauses all bots |
| `POST /bots` | Creates a bot, which is paused, and returns its `id` |
| `PUT /bots/{id}` | Changes a paused bot |
| `DELETE /bots/{id}` | Deletes a paused bot and its runs. The stocks stay in the account, and the orders stay in the transaction log. |
| `POST /bots/{id}/start` | Lets the bot trade |
| `POST /bots/{id}/pause` | Sends no more orders. The bot still waits for those that the broker already has. |
| `POST /bots/{id}/rebalance` | Starts a run now |
| `GET /health` | Shows that the API is running |

Docker Compose opens no port for the API. With `make api`, there is interactive documentation at
http://localhost:8000/docs.

Errors are JSON with a `detail` field, which the page shows:

| Status | Reason |
|---|---|
| 401 | The token is missing, wrong or too old |
| 404 | The user has no such bot |
| 409 | It does not work right now, for example because another bot is running |
| 422 | The input is not valid |
| 500 | Something in the API does not work, for example the database. The log has the reason. |
| 502 | Webull does not answer, or refuses the request |

## Settings

The first `make up` writes the first six of these to `.env`, with random values. They have no
default, and nothing starts without them. The others are optional lines in the same file. The deploy
job in [ci.yml](.github/workflows/ci.yml) fills them from the variables and secrets of the GitHub
repository.

| Variable | Default | Meaning |
|---|---|---|
| `JWT_SECRET` | | Signs the tokens of the login service. At least 32 characters. Whoever has it can act as any user. With a new one, everybody has to log in again. |
| `ENCRYPTION_KEY` | | Encrypts the Webull keys of the users. 64 hexadecimal digits. With a new one, they have to connect their accounts again. |
| `POSTGRES_PASSWORD` | | Docker Compose creates the database with it when it first starts. To change it later, first change it in the database, with `ALTER USER`. |
| `AUTH_DB_PASSWORD`, `REST_DB_PASSWORD`, `API_DB_PASSWORD` | | The database users of GoTrue, PostgREST and the API. `make up` also changes them in the database. |
| `SITE_URL` | `http://localhost:3000` | Address of the page. With `https`, browsers send the session only over HTTPS. |
| `CHECK_INTERVAL` | `15` | Seconds between two checks of the accounts. Webull allows only 10 requests of a kind in 30 seconds. |
| `LOG_LEVEL` | `INFO` | How much the API writes to its output. With `WARNING`, there are only problems, and no orders. |
| `POSTGRES_DB` | `rebalance` | Docker Compose creates this database when it first starts |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `localhost`, `5432` | Address of PostgreSQL. In Docker Compose, the default host is its own container, and the port is the one on your computer. On another server, the administrator must be `postgres`. |
| `WEB_PORT`, `GATEWAY_PORT` | `3000`, `8001` | Ports on your computer for the page and for nginx |

## Good to know

- **There is no real money in here.** The address of the test system is in
  [webull.py](api/app/brokers/webull.py), and no setting changes it. A real account also needs an
  access token, which this app never asks for.
- **The prices for paper money are made up.** They are the same for everybody and move all the time,
  but they have nothing to do with the real ones. There are no fees, and the market is always open.
- **It is not ready for the internet.** Everybody who can open the page can sign up, nobody can get
  a new password by email, and nothing slows down somebody who tries many passwords. So Docker
  Compose opens the ports on your own computer only. GoTrue can close the sign-up and send emails,
  with more settings for `auth` in [docker-compose.yml](docker-compose.yml). A server in front of
  the page can add HTTPS, and limit the tries. Then also set `SITE_URL`.

## Development

Needs [uv](https://docs.astral.sh/uv/), [Bun](https://bun.sh/), Docker, `make` and `openssl`.

```bash
make setup    # install Python 3.15 and the dependencies
make api      # the API on port 8000, restarts after a change
make web      # in a second terminal: the page on http://localhost:3000
make lint     # Ruff, mypy, Biome and TypeScript
make test     # starts PostgreSQL
make smoke    # checks a stack started with make up
```

`make web` uses the same port as `make up`, so stop that one first with `make down`.

```
api/
  app/main.py          Endpoints
  app/scheduler.py     Checks all accounts, again and again
  app/engine.py        Starts a run, sends its orders, and waits for them
  app/planner.py       Finds the orders that an account needs
  app/brokers/         Paper money and Webull
  app/accounts.py      The account of a user, and its connection to Webull
  app/bots.py          The bots in the database, and what users may change
  app/transactions.py  The log of all orders that are done
  app/auth.py          Checks the token of the user
  app/keys.py          Encrypts the Webull keys
  app/migrate.py       Creates the database users and the tables
  migrations/          The tables, and who may read them
gateway/nginx.conf     One address for GoTrue and PostgREST
web/
  app/                 The pages, and what their forms do
  components/          The parts of the pages
  lib/                 Calls the API and Supabase
  proxy.ts             Renews the session, and shows the login
  tests/smoke.ts       Uses the running site like a browser
```

The tests of the API use a real PostgreSQL, with a database of their own. CI also builds the images,
starts them, signs up, and lets a bot buy stocks with paper money.

## Upgrading from version 1

- Stop version 1 with `docker compose down` before you update, because its `compose.yml` is gone
  after that.
- Version 2 starts with a new database, and cannot read the old one. Sign up, and create your bots
  again. There is no demo user any more.
- **Do not use the keys and passwords of version 1 again.** They are in the public Git history.
- `make up` is all that you need now. The files in `infra/` and the `.env` files of the environments
  are gone.
- `supabase/` is gone. The API in Python also does what the one in Deno did, and the tables are in
  `api/migrations/`.
- Each user chooses paper money or Webull on the page, so `BROKER_MODE` is gone.
- A bot has an interval, a drift limit, or both. This replaces `trigger_type`. `max_orders` is gone,
  because a run has at most one order for each stock.

## License

MIT, see [LICENSE](LICENSE).
