import type { Metadata } from "next";
import { saveBot } from "@/app/actions";
import { BotForm } from "@/components/bot-form";

export const metadata: Metadata = { title: "New bot" };

export default function Page() {
  return (
    <>
      <h1 className="text-xl font-semibold">New bot</h1>
      <BotForm action={saveBot.bind(null, null)} button="Create the bot" />
    </>
  );
}
