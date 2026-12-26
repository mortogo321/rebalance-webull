import type { Metadata } from "next";
import type { ReactNode } from "react";
import { controlBot, deleteBot } from "@/app/actions";
import { Allocation } from "@/components/allocation";
import { AutoRefresh } from "@/components/auto-refresh";
import { Form } from "@/components/form";
import { RunList } from "@/components/run-list";
import { Time } from "@/components/time";
import { Badge, Button, ButtonLink, Card } from "@/components/ui";
import { getBot, getRuns } from "@/lib/bots";
import { describeRule, money, percent } from "@/lib/format";

export async function generateMetadata({ params }: PageProps<"/bots/[id]">): Promise<Metadata> {
  const { id } = await params;
  const bot = await getBot(id);
  return { title: bot.name };
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted">{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export default async function Page({ params }: PageProps<"/bots/[id]">) {
  const { id } = await params;
  const bot = await getBot(id);
  const runs = await getRuns(bot.id);
  const isRunning = bot.status === "running";
  // After a pause, the bot still waits for the orders that the broker already has
  const isActive = isRunning || runs.some((run) => run.status === "running");
  return (
    <>
      {isActive && <AutoRefresh />}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-xl font-semibold">
          {bot.name} <Badge status={bot.status} />
        </h1>
        <Form action={controlBot.bind(null, bot.id)} className="flex flex-wrap items-center gap-2">
          {isRunning ? (
            <>
              <Button name="action" value="rebalance">
                Rebalance now
              </Button>
              <Button name="action" value="pause" variant="secondary">
                Pause
              </Button>
            </>
          ) : (
            <Button name="action" value="start">
              Start
            </Button>
          )}
        </Form>
        {!isActive && (
          <>
            <ButtonLink href={`/bots/${bot.id}/edit`} variant="secondary">
              Edit
            </ButtonLink>
            <Form
              action={deleteBot.bind(null, bot.id)}
              question="Delete this bot and its runs? The stocks stay in the account, and the orders stay under Transactions."
              className="flex flex-wrap items-center gap-2"
            >
              <Button variant="danger">Delete</Button>
            </Form>
          </>
        )}
      </div>

      {bot.note && (
        <p className="rounded-xl border border-warning/30 bg-warning/12 px-5 py-3 text-sm text-warning">
          {bot.note}
        </p>
      )}

      <Card title="Settings">
        <p>{describeRule(bot)}</p>
        <dl className="grid grid-cols-2 gap-4 tabular-nums sm:grid-cols-3">
          <Fact name="Investment">{money(bot.investment_amount)}</Fact>
          <Fact name="Cash buffer">{percent(bot.cash_buffer_bps)}</Fact>
          <Fact name="Smallest order">{money(bot.min_order_value)}</Fact>
          <Fact name="Parts of a share">{bot.allow_fractional ? "Yes" : "No"}</Fact>
          <Fact name="Last check">
            {bot.checked_at ? <Time value={bot.checked_at} /> : "Never"}
          </Fact>
          <Fact name="Next run">
            {bot.next_run_at && <Time value={bot.next_run_at} />}
            {!bot.next_run_at && (isRunning ? "At the drift limit" : "Not before you start it")}
          </Fact>
        </dl>
      </Card>

      {bot.allocation ? (
        <Card
          title="Allocation"
          extra={
            bot.drift_bps !== null && (
              <span className="text-sm text-muted">Drift: {percent(bot.drift_bps)}</span>
            )
          }
        >
          <Allocation weights={bot.allocation} />
        </Card>
      ) : (
        <Card title="Targets">
          <ul className="flex flex-wrap gap-x-8 gap-y-2 tabular-nums">
            {bot.bot_targets.map((target) => (
              <li key={target.symbol}>
                <strong>{target.symbol}</strong> {percent(target.weight_bps)}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card title="Runs">
        {runs.length > 0 ? (
          <RunList runs={runs} />
        ) : (
          <p className="text-muted">
            {isRunning ? "The first run starts in a few seconds." : "This bot has not traded yet."}
          </p>
        )}
      </Card>
    </>
  );
}
