"use client";

import { useState } from "react";
import { Form, type FormAction } from "@/components/form";
import { Button, Card, Field, INPUT } from "@/components/ui";
import type { BotSettings } from "@/lib/bots";
import { percent } from "@/lib/format";
import { FULL, splitEvenly, sumBps } from "@/lib/weights";

const NEW_BOT: BotSettings = {
  name: "",
  investment_amount: 20_000,
  interval_minutes: 60,
  drift_limit_bps: 500,
  min_order_value: 25,
  cash_buffer_bps: 200,
  allow_fractional: false,
  bot_targets: [
    { symbol: "AAPL", weight_bps: 4000 },
    { symbol: "MSFT", weight_bps: 3500 },
    { symbol: "NVDA", weight_bps: 2500 },
  ],
};
const MAX_STOCKS = 20;

interface Row {
  id: number;
  symbol: string;
  /** Percent, as the user types it */
  weight: string;
}

/** The fields of a new bot, or of one that is there already */
export function BotForm({
  action,
  bot = NEW_BOT,
  button,
}: {
  action: FormAction;
  bot?: BotSettings;
  button: string;
}) {
  const [rows, setRows] = useState<Row[]>(() =>
    bot.bot_targets.map(({ symbol, weight_bps }, id) => ({
      id,
      symbol,
      weight: String(weight_bps / 100),
    })),
  );
  const total = sumBps(rows.map((row) => row.weight));

  function change(id: number, values: Partial<Row>) {
    setRows(rows.map((row) => (row.id === id ? { ...row, ...values } : row)));
  }

  function add() {
    const id = Math.max(...rows.map((row) => row.id)) + 1;
    setRows([...rows, { id, symbol: "", weight: "" }]);
  }

  function split() {
    const weights = splitEvenly(rows.length);
    setRows(rows.map((row, index) => ({ ...row, weight: weights[index] ?? "" })));
  }

  return (
    <Form action={action} className="space-y-6">
      <Card
        title="Stocks"
        extra={
          <output className={total === FULL ? "text-sm text-positive" : "text-sm text-negative"}>
            {percent(total)} of 100 %
          </output>
        }
      >
        <ul className="space-y-3">
          {rows.map((row, index) => (
            <li key={row.id} className="flex items-center gap-2">
              <input
                name="symbol"
                aria-label={`Symbol of stock ${index + 1}`}
                value={row.symbol}
                onChange={(event) => change(row.id, { symbol: event.target.value })}
                placeholder="AAPL"
                pattern="[A-Za-z][A-Za-z0-9.\-]*"
                title="Letters, digits, dots and hyphens"
                maxLength={10}
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                required
                className={`${INPUT} min-w-0 uppercase`}
              />
              <input
                name="weight"
                aria-label={`Weight of stock ${index + 1} in percent`}
                value={row.weight}
                onChange={(event) => change(row.id, { weight: event.target.value })}
                type="number"
                min="0.01"
                max="100"
                step="0.01"
                required
                className={`${INPUT} max-w-24 text-right tabular-nums`}
              />
              <span aria-hidden="true">%</span>
              <Button
                type="button"
                variant="secondary"
                aria-label={`Remove stock ${index + 1}`}
                onClick={() => setRows(rows.filter(({ id }) => id !== row.id))}
                disabled={rows.length === 1}
              >
                Remove
              </Button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            onClick={add}
            disabled={rows.length === MAX_STOCKS}
          >
            Add a stock
          </Button>
          <Button type="button" variant="secondary" onClick={split}>
            Split evenly
          </Button>
        </div>
      </Card>

      <Card title="Money">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Name of the bot"
            name="name"
            defaultValue={bot.name}
            maxLength={50}
            autoComplete="off"
            required
          />
          <Field
            label="Investment in dollars"
            name="investment_amount"
            type="number"
            min="100"
            max="1000000000"
            step="0.01"
            defaultValue={bot.investment_amount}
            hint="The bot never has more than this in stocks."
            required
          />
          <Field
            label="Cash buffer in percent"
            name="cash_buffer"
            type="number"
            min="0"
            max="50"
            step="0.01"
            defaultValue={bot.cash_buffer_bps / 100}
            hint="This part of the investment stays in cash."
            required
          />
          <Field
            label="Smallest order in dollars"
            name="min_order_value"
            type="number"
            min="0"
            max="1000000000"
            step="0.01"
            defaultValue={bot.min_order_value}
            hint="The bot does not send orders below this value."
            required
          />
        </div>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            name="allow_fractional"
            defaultChecked={bot.allow_fractional}
            className="size-4 accent-accent"
          />
          Buy and sell parts of a share
        </label>
      </Card>

      <Card title="When to trade">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Interval in minutes"
            name="interval_minutes"
            type="number"
            min="5"
            max="525600"
            defaultValue={bot.interval_minutes ?? ""}
            hint="Leave it empty to trade only at the drift limit."
          />
          <Field
            label="Drift limit in percent"
            name="drift_limit"
            type="number"
            min="0.1"
            max="100"
            step="0.01"
            defaultValue={bot.drift_limit_bps ? bot.drift_limit_bps / 100 : ""}
            hint="Trade as soon as a stock is this far away from its target. Leave it empty to trade only at the interval."
          />
        </div>
      </Card>

      <Button>{button}</Button>
    </Form>
  );
}
