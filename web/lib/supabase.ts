import { type CookieMethodsServer, createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import { cache } from "react";

const SUPABASE_URL =
  process.env.SUPABASE_URL ?? `http://localhost:${process.env.GATEWAY_PORT ?? 8001}`;
const IS_HTTPS = process.env.SITE_URL?.startsWith("https://") ?? false;

/** The session is in cookies that scripts in the browser cannot read, so use this only on the server. */
export function createSupabase(cookies: CookieMethodsServer) {
  // This gateway needs no key, but the client does not start without one
  return createServerClient(SUPABASE_URL, "not-used", {
    cookieOptions: { name: "rebalance-session", httpOnly: true, secure: IS_HTTPS },
    cookies,
  });
}

/** The client for pages and actions. It reads with the rights of the user. */
export const getSupabase = cache(async () => {
  const store = await cookies();
  return createSupabase({
    getAll: () => store.getAll(),
    setAll(changes) {
      try {
        for (const { name, value, options } of changes) {
          store.set(name, value, options);
        }
      } catch {
        // Only actions can set cookies. For a page, proxy.ts has renewed the session already.
      }
    },
  });
});
