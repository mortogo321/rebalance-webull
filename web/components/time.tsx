"use client";

import { useSyncExternalStore } from "react";

const FORMAT = {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
} as const;

/** Only the browser knows the time zone of the user, so the server writes UTC first. */
export function Time({ value }: { value: string }) {
  const isBrowser = useSyncExternalStore(
    () => () => {},
    () => true,
    () => false,
  );
  const date = new Date(value);
  return (
    <time dateTime={value}>
      {isBrowser
        ? date.toLocaleString("en-GB", FORMAT)
        : `${date.toLocaleString("en-GB", { ...FORMAT, timeZone: "UTC" })} UTC`}
    </time>
  );
}
