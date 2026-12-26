import type { Metadata } from "next";
import { saveBot } from "@/app/actions";
import { BotForm } from "@/components/bot-form";
import { getBot } from "@/lib/bots";

export const metadata: Metadata = { title: "Edit the bot" };

export default async function Page({ params }: PageProps<"/bots/[id]/edit">) {
  const { id } = await params;
  const bot = await getBot(id);
  return (
    <>
      <h1 className="text-xl font-semibold">Edit {bot.name}</h1>
      <BotForm action={saveBot.bind(null, bot.id)} bot={bot} button="Save the changes" />
    </>
  );
}
