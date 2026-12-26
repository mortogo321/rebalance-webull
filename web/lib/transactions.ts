import type { Order } from "@/lib/bots";
import { getSupabase } from "@/lib/supabase";

const PAGE_SIZE = 50;

/** An order that is done, also if its bot is gone */
export interface Transaction extends Order {
  status: "filled" | "failed";
  /** The name of the bot at that time */
  bot_name: string;
  /** The end of the Webull app key, or null for paper money */
  key_hint: string | null;
  /** Why the bot traded */
  reason: string;
  amount: number | null;
  finished_at: string;
}

/** Return one page of the log, with the newest transaction first. */
export async function getTransactions(
  page: number,
): Promise<{ transactions: Transaction[]; hasOlder: boolean }> {
  const supabase = await getSupabase();
  const start = (page - 1) * PAGE_SIZE;
  const { data } = await supabase
    .from("transactions")
    .select()
    .order("finished_at", { ascending: false })
    .order("id")
    // One more than the page shows, to find out if there are older ones
    .range(start, start + PAGE_SIZE)
    .throwOnError();
  return { transactions: data.slice(0, PAGE_SIZE), hasOlder: data.length > PAGE_SIZE };
}
