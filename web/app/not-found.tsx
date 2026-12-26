import type { Metadata } from "next";
import { ButtonLink } from "@/components/ui";

export const metadata: Metadata = { title: "Not found" };

export default function NotFound() {
  return (
    <div className="space-y-4 py-16 text-center">
      <h1 className="text-xl font-semibold">This page does not exist</h1>
      <ButtonLink href="/">Go to your bots</ButtonLink>
    </div>
  );
}
