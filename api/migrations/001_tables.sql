-- PostgREST serves the tables in the schema public, and row level security shows users only their
-- own rows there. It does not serve the schema private. Only the API can change something.
-- All weights are in basis points (bps): 100 bps are 1 %.

CREATE TABLE public.bots (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  name text NOT NULL,
  status text NOT NULL DEFAULT 'paused' CHECK (status IN ('paused', 'running')),
  -- The bot never has more than this in stocks
  investment_amount numeric(20, 4) NOT NULL CHECK (investment_amount > 0),
  -- The bot trades each time this interval is over, when a weight is this far from its target,
  -- or both
  interval_minutes integer CHECK (interval_minutes > 0),
  drift_limit_bps integer CHECK (drift_limit_bps > 0),
  min_order_value numeric(20, 4) NOT NULL CHECK (min_order_value >= 0),
  -- This part of the money always stays in cash
  cash_buffer_bps integer NOT NULL CHECK (cash_buffer_bps BETWEEN 0 AND 5000),
  allow_fractional boolean NOT NULL,
  -- The bot is due at this time, whatever the drift is
  next_run_at timestamptz,
  -- After a failed run, the drift does not start a new one before this time
  retry_at timestamptz,
  -- What the last check found that worked
  checked_at timestamptz,
  drift_bps integer,
  allocation jsonb,
  -- Why the last check did not work, or could not trade
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, name),
  CHECK (num_nonnulls(interval_minutes, drift_limit_bps) > 0)
);

-- The bots of a user share one account, so two of them would undo the trades of each other
CREATE UNIQUE INDEX one_running_bot ON public.bots (user_id) WHERE status = 'running';

CREATE TABLE public.bot_targets (
  bot_id uuid REFERENCES public.bots ON DELETE CASCADE,
  symbol text,
  weight_bps integer NOT NULL CHECK (weight_bps BETWEEN 1 AND 10000),
  PRIMARY KEY (bot_id, symbol)
);

CREATE TABLE public.runs (
  id uuid PRIMARY KEY,
  bot_id uuid NOT NULL REFERENCES public.bots ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'succeeded', 'failed')),
  -- Why the bot started it
  reason text NOT NULL,
  -- What the account looked like before
  drift_bps integer NOT NULL,
  allocation jsonb NOT NULL,
  -- Symbol -> why the run did not trade it, although its weight was not right
  skipped jsonb NOT NULL DEFAULT '{}',
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);

CREATE INDEX ON public.runs (bot_id, started_at DESC);
-- A run ends when all its orders are done, and only then the bot can start the next one
CREATE UNIQUE INDEX one_open_run ON public.runs (bot_id) WHERE status = 'running';

CREATE TABLE public.orders (
  -- The broker knows the order by this ID too
  id uuid PRIMARY KEY,
  run_id uuid NOT NULL REFERENCES public.runs ON DELETE CASCADE,
  symbol text NOT NULL,
  side text NOT NULL CHECK (side IN ('buy', 'sell')),
  quantity numeric(20, 8) NOT NULL CHECK (quantity > 0),
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'filled', 'failed')),
  filled_quantity numeric(20, 8) NOT NULL DEFAULT 0,
  -- The average of what was filled
  price numeric(20, 4),
  -- Why it failed
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  -- A run trades each stock only once, also when it goes on after a crash
  UNIQUE (run_id, symbol)
);

ALTER TABLE public.bots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.bot_targets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;

-- PostgREST checks the token of the request, and puts its content into this setting
CREATE POLICY own_bots ON public.bots FOR SELECT TO authenticated USING (
  user_id = (
    SELECT (nullif(current_setting('request.jwt.claims', true), '')::json ->> 'sub')::uuid
  )
);
-- These see only the rows that the policy above shows
CREATE POLICY own_targets ON public.bot_targets FOR SELECT TO authenticated USING (
  EXISTS (SELECT FROM public.bots WHERE bots.id = bot_id)
);
CREATE POLICY own_runs ON public.runs FOR SELECT TO authenticated USING (
  EXISTS (SELECT FROM public.bots WHERE bots.id = bot_id)
);
CREATE POLICY own_orders ON public.orders FOR SELECT TO authenticated USING (
  EXISTS (SELECT FROM public.runs WHERE runs.id = run_id)
);

CREATE TABLE private.webull_accounts (
  user_id uuid PRIMARY KEY,
  -- Two users would undo the trades of each other
  account_id text NOT NULL UNIQUE,
  -- Only the API can decrypt this
  encrypted_keys bytea NOT NULL,
  -- The end of the app key, so that users can see which one it is
  key_hint text NOT NULL,
  connected_at timestamptz NOT NULL DEFAULT now()
);

-- Everybody without a Webull account trades with paper money. The cash and the positions of a
-- paper account are the sums of its trades.
CREATE TABLE private.paper_trades (
  -- The ID of the order
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  symbol text NOT NULL,
  -- Negative for a sell
  quantity numeric(20, 8) NOT NULL CHECK (quantity <> 0),
  price numeric(20, 4) NOT NULL CHECK (price > 0),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON private.paper_trades (user_id);

GRANT SELECT ON public.bots, public.bot_targets, public.runs, public.orders TO authenticated;
GRANT USAGE ON SCHEMA private TO api;
GRANT SELECT, INSERT, UPDATE, DELETE ON
  public.bots, public.bot_targets, public.runs, public.orders,
  private.webull_accounts, private.paper_trades
TO api;
