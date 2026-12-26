import { redirect } from "next/navigation";
import { getSupabase } from "@/lib/supabase";

const API_URL = process.env.API_URL ?? "http://localhost:8000";

/** The API did not do it. The message says why, in words for the user. */
export class ApiError extends Error {}

/** Call the API as the user who is logged in. */
export async function callApi<Answer = void>(
  method: "GET" | "POST" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
): Promise<Answer> {
  const supabase = await getSupabase();
  const { data } = await supabase.auth.getSession();
  if (!data.session) {
    redirect("/login");
  }
  const request = {
    method,
    headers: {
      Authorization: `Bearer ${data.session.access_token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
    // A run waits for the broker after each order
    signal: AbortSignal.timeout(60_000),
  };
  const response = await fetch(API_URL + path, request).catch((error) => {
    console.error(`${method} ${path}:`, error);
    throw new ApiError("The API does not answer. Please try again later.");
  });
  const answer = response.status === 204 ? undefined : await response.json();
  if (!response.ok) {
    throw new ApiError(answer.detail);
  }
  return answer;
}
