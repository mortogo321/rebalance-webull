import { notFound } from "next/navigation";
import { cache } from "react";
import { getSupabase } from "@/lib/supabase";

export interface Target {
  symbol: string;
  weight_bps: number;
}

/** What users can change */
export interface BotSettings {
  name: string;
  investment_amount: number;
  interval_minutes: number | null;
  drift_limit_bps: number | null;
  min_order_value: number;
  cash_buffer_bps: number;
  allow_fractional: boolean;
  bot_targets: Target[];
}

export interface Bot extends BotSettings {
  id: string;
  status: "paused" | "running";
  next_run_at: string | null;
  /** The last check that worked, and what it found */
  checked_at: string | null;
  drift_bps: number | null;
  allocation: Weight[] | null;
  /** Why the last check did not work, or could not trade */
  note: string | null;
}

/** One stock when the bot looked at it the last time */
export interface Weight {
  symbol: string;
  quantity: string;
  price: string;
  value: string;
  weight_bps: number;
  target_bps: number;
}

export interface Order {
  id: string;
  symbol: string;
  side: "buy" | "sell";
  quantity: number;
  status: "open" | "filled" | "failed";
  filled_quantity: number;
  price: number | null;
  error: string | null;
}

export interface Run {
  id: string;
  status: "running" | "succeeded" | "failed";
  reason: string;
  /** Symbol -> why the bot did not trade it */
  skipped: Record<string, string>;
  started_at: string;
  orders: Order[];
}

// The database shows users only their own rows, so no query has to ask for the user

/** Return all bots. The one that is running comes first. */
export async function getBots(): Promise<Bot[]> {
  const supabase = await getSupabase();
  const { data } = await supabase
    .from("bots")
    .select("*, bot_targets(symbol, weight_bps)")
    .order("status", { ascending: false })
    .order("name")
    .throwOnError();
  return data;
}

/** Return the bot, or show the page for wrong addresses. */
export const getBot = cache(async (id: string): Promise<Bot> => {
  const supabase = await getSupabase();
  const { data, error } = await supabase
    .from("bots")
    .select("*, bot_targets(symbol, weight_bps)")
    .eq("id", id)
    .order("weight_bps", { referencedTable: "bot_targets", ascending: false })
    .order("symbol", { referencedTable: "bot_targets" })
    .maybeSingle();
  // 22P02: the ID in the address is no UUID
  if (error && error.code !== "22P02") {
    throw new Error(error.message);
  }
  return data ?? notFound();
});

/** Return the last runs, with the newest one first. */
export async function getRuns(botId: string): Promise<Run[]> {
  const supabase = await getSupabase();
  const { data } = await supabase
    .from("runs")
    .select("*, orders(*)")
    .eq("bot_id", botId)
    .order("started_at", { ascending: false })
    .order("created_at", { referencedTable: "orders" })
    .limit(20)
    .throwOnError();
  return data;
}
