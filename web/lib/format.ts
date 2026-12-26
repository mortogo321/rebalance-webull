import type { Order } from "@/lib/bots";

const DOLLARS = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const SHARES = new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 });

// The database sends numbers. The API and the allocation of a bot have texts, with all decimals.

export function money(value: number | string): string {
  return DOLLARS.format(Number(value));
}

export function shares(value: number | string): string {
  return SHARES.format(Number(value));
}

/** Return "3 of 5" if the broker did not get all shares of an order. */
export function filledShares(order: Pick<Order, "status" | "quantity" | "filled_quantity">) {
  const isPartial = order.status !== "open" && order.filled_quantity !== order.quantity;
  return `${isPartial ? `${shares(order.filled_quantity)} of ` : ""}${shares(order.quantity)}`;
}

export function percent(bps: number): string {
  return `${(bps / 100).toFixed(2)} %`;
}

/** Say when the bot trades. It has an interval, a drift limit, or both. */
export function describeRule(bot: {
  interval_minutes: number | null;
  drift_limit_bps: number | null;
}): string {
  const rules: string[] = [];
  if (bot.interval_minutes) {
    rules.push(`every ${bot.interval_minutes} minutes`);
  }
  if (bot.drift_limit_bps) {
    rules.push(`when a stock is ${bot.drift_limit_bps / 100} % away from its target`);
  }
  return `Trades ${rules.join(", or ")}`;
}
