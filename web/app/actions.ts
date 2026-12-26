"use server";

import { type AuthError, isAuthApiError } from "@supabase/supabase-js";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { FormState } from "@/components/form";
import { ApiError, callApi } from "@/lib/api";
import { getSupabase } from "@/lib/supabase";
import { toBps } from "@/lib/weights";

// Everybody can call these with any input. The API and the login service check all of it.

function read(form: FormData, name: string): string {
  return String(form.get(name) ?? "").trim();
}

function readCredentials(form: FormData) {
  // Spaces belong to a password
  return { email: read(form, "email"), password: String(form.get("password") ?? "") };
}

function explain(error: AuthError): FormState {
  return {
    error: isAuthApiError(error)
      ? error.message
      : "The login service does not answer. Please try again later.",
  };
}

/** Say why the API did not do it. Other errors go on, also the one that redirect() throws. */
function explainApi(error: unknown): FormState {
  if (error instanceof ApiError) {
    return { error: error.message };
  }
  throw error;
}

export async function logIn(_state: FormState, form: FormData): Promise<FormState> {
  const supabase = await getSupabase();
  const { error } = await supabase.auth.signInWithPassword(readCredentials(form));
  return error ? explain(error) : redirect("/");
}

export async function signUp(_state: FormState, form: FormData): Promise<FormState> {
  const supabase = await getSupabase();
  const { error } = await supabase.auth.signUp(readCredentials(form));
  return error ? explain(error) : redirect("/");
}

export async function logOut(): Promise<never> {
  const supabase = await getSupabase();
  // Only here, and not on the other devices of the user
  await supabase.auth.signOut({ scope: "local" });
  redirect("/login");
}

/** Create a bot, or change the one with this ID. */
export async function saveBot(
  id: string | null,
  _state: FormState,
  form: FormData,
): Promise<FormState> {
  const driftLimit = read(form, "drift_limit");
  const weights = form.getAll("weight").map(String);
  const bot = {
    name: read(form, "name"),
    targets: form.getAll("symbol").map((symbol, index) => ({
      symbol: String(symbol).trim(),
      weight_bps: toBps(weights[index] ?? ""),
    })),
    investment_amount: read(form, "investment_amount"),
    interval_minutes: read(form, "interval_minutes") || null,
    drift_limit_bps: driftLimit ? toBps(driftLimit) : null,
    min_order_value: read(form, "min_order_value"),
    cash_buffer_bps: toBps(read(form, "cash_buffer")),
    allow_fractional: form.has("allow_fractional"),
  };
  let savedId = id;
  try {
    if (savedId) {
      await callApi("PUT", `/bots/${encodeURIComponent(savedId)}`, bot);
    } else {
      savedId = (await callApi<{ id: string }>("POST", "/bots", bot)).id;
    }
  } catch (error) {
    return explainApi(error);
  }
  redirect(`/bots/${savedId}`);
}

export async function deleteBot(id: string): Promise<FormState> {
  try {
    await callApi("DELETE", `/bots/${encodeURIComponent(id)}`);
  } catch (error) {
    return explainApi(error);
  }
  redirect("/");
}

/** Do what the button says. */
export async function controlBot(
  id: string,
  _state: FormState,
  form: FormData,
): Promise<FormState> {
  const action = read(form, "action");
  if (!["start", "pause", "rebalance"].includes(action)) {
    return { error: "There is no such action" };
  }
  try {
    await callApi("POST", `/bots/${encodeURIComponent(id)}/${action}`);
  } catch (error) {
    return explainApi(error);
  }
  refresh();
  return {};
}

export async function connect(_state: FormState, form: FormData): Promise<FormState> {
  try {
    await callApi("PUT", "/connection", {
      app_key: read(form, "app_key"),
      app_secret: read(form, "app_secret"),
    });
  } catch (error) {
    return explainApi(error);
  }
  refresh();
  return {};
}

export async function disconnect(): Promise<FormState> {
  try {
    await callApi("DELETE", "/connection");
  } catch (error) {
    return explainApi(error);
  }
  refresh();
  return {};
}
