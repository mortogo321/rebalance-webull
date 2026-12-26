import Link from "next/link";
import { Suspense } from "react";
import { AccountCard } from "@/components/account-card";
import { Time } from "@/components/time";
import { Badge, ButtonLink, Card, Table } from "@/components/ui";
import { getBots } from "@/lib/bots";
import { describeRule, money, percent } from "@/lib/format";

export default async function Page() {
  const bots = await getBots();
  return (
    <>
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-xl font-semibold">Your bots</h1>
        <ButtonLink href="/bots/new">New bot</ButtonLink>
      </div>
      {bots.length > 0 ? (
        <Card title="Bots">
          <Table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Status</th>
                <th className="text-right">Investment</th>
                <th className="text-right">Drift</th>
                <th className="pr-0">Last check</th>
              </tr>
            </thead>
            <tbody>
              {bots.map((bot) => (
                <tr key={bot.id}>
                  <td className="min-w-48">
                    <Link
                      href={`/bots/${bot.id}`}
                      prefetch={false}
                      className="font-medium text-accent underline"
                    >
                      {bot.name}
                    </Link>
                    <p className="text-xs text-muted">{bot.note ?? describeRule(bot)}</p>
                  </td>
                  <td>
                    <Badge status={bot.status} />
                  </td>
                  <td className="text-right">{money(bot.investment_amount)}</td>
                  <td className="whitespace-nowrap text-right">
                    {bot.drift_bps === null ? "–" : percent(bot.drift_bps)}
                  </td>
                  <td className="whitespace-nowrap pr-0">
                    {bot.checked_at ? <Time value={bot.checked_at} /> : "Never"}
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      ) : (
        <Card title="No bots yet">
          <p className="text-muted">
            A bot buys the stocks that you choose, and keeps each one at its target weight.
          </p>
        </Card>
      )}
      <Suspense
        fallback={
          <Card title="Account">
            <p className="text-muted">Loading …</p>
          </Card>
        }
      >
        <AccountCard />
      </Suspense>
    </>
  );
}
