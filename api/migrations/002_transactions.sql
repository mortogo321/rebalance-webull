-- The log of all orders that are done, also of those that failed. It stays when the user deletes the
-- bot, so it keeps its own copy of everything. The API can add rows, but not change or delete them.

CREATE TABLE public.transactions (
  -- The ID of the order
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL,
  -- The name of the bot at that time
  bot_name text NOT NULL,
  -- The end of the Webull app key, or NULL for paper money
  key_hint text,
  -- Why the bot traded
  reason text NOT NULL,
  symbol text NOT NULL,
  side text NOT NULL CHECK (side IN ('buy', 'sell')),
  quantity numeric(20, 8) NOT NULL,
  status text NOT NULL CHECK (status IN ('filled', 'failed')),
  -- A failed order can have a part that was filled before
  filled_quantity numeric(20, 8) NOT NULL,
  price numeric(20, 4),
  amount numeric(20, 2) GENERATED ALWAYS AS (round(filled_quantity * price, 2)) STORED,
  error text,
  finished_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ON public.transactions (user_id, finished_at DESC);

ALTER TABLE public.transactions ENABLE ROW LEVEL SECURITY;

CREATE POLICY own_transactions ON public.transactions FOR SELECT TO authenticated USING (
  user_id = (
    SELECT (nullif(current_setting('request.jwt.claims', true), '')::json ->> 'sub')::uuid
  )
);

GRANT SELECT ON public.transactions TO authenticated;
GRANT SELECT, INSERT ON public.transactions TO api;
