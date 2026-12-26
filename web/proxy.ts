import type { SetAllCookies } from "@supabase/ssr";
import { type NextRequest, NextResponse } from "next/server";
import { createSupabase } from "@/lib/supabase";

export const config = { matcher: "/((?!_next/|icon.svg).*)" };

/** Renews the session, which pages cannot do, and shows the login to everybody without one. */
export async function proxy(request: NextRequest) {
  const cookies: Parameters<SetAllCookies>[0] = [];
  const headers: Record<string, string> = {};
  const supabase = createSupabase({
    getAll: () => request.cookies.getAll(),
    setAll(newCookies, newHeaders) {
      // The page has to see the new session too
      for (const { name, value } of newCookies) {
        request.cookies.set(name, value);
      }
      cookies.push(...newCookies);
      Object.assign(headers, newHeaders);
    },
  });
  const { data } = await supabase.auth.getClaims();

  const isLogin = ["/login", "/signup"].includes(request.nextUrl.pathname);
  const isLoggedIn = data !== null;
  // A POST is an action. Actions check the login themselves.
  const response =
    isLogin === isLoggedIn && request.method !== "POST"
      ? NextResponse.redirect(new URL(isLogin ? "/" : "/login", request.url))
      : NextResponse.next({ request });
  for (const { name, value, options } of cookies) {
    response.cookies.set(name, value, options);
  }
  for (const [name, value] of Object.entries(headers)) {
    response.headers.set(name, value);
  }
  return response;
}
