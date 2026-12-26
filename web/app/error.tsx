"use client";

import { Button } from "@/components/ui";

/** The log of the server has the reason. */
export default function ErrorPage({ retry }: { retry: () => void }) {
  return (
    <div className="space-y-4 py-16 text-center">
      <h1 className="text-xl font-semibold">Something went wrong</h1>
      <Button type="button" onClick={retry}>
        Try again
      </Button>
    </div>
  );
}
