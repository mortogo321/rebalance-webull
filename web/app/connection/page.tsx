import type { Metadata } from "next";
import { connect, disconnect } from "@/app/actions";
import { Form } from "@/components/form";
import { Time } from "@/components/time";
import { Button, Card, Field } from "@/components/ui";
import { callApi } from "@/lib/api";
import type { Connection } from "@/lib/connection";

export const metadata: Metadata = { title: "Webull" };

export default async function Page() {
  const connection = await callApi<Connection | null>("GET", "/connection");
  return (
    <>
      <h1 className="text-xl font-semibold">Webull</h1>
      {connection ? (
        <Card title="Your bots trade in a Webull test account">
          <p>
            The app key ends with <strong>{connection.key_hint}</strong>. You connected it on{" "}
            <Time value={connection.connected_at} />.
          </p>
          <Form action={disconnect} question="Delete the keys, and pause all bots?">
            <Button variant="danger">Disconnect</Button>
            <p className="text-xs text-muted">
              This deletes the keys and pauses all bots. Then they trade with paper money again.
            </p>
          </Form>
        </Card>
      ) : (
        <>
          <Card title="Your bots trade with paper money">
            <p>
              Every account starts with $100,000 that does not exist. The prices are made up too,
              and they change every minute.
            </p>
          </Card>
          <Card title="Connect a Webull test account">
            <p className="text-muted">
              Only the test environment of the Webull OpenAPI works here, so no bot can touch real
              money. The keys are encrypted before they are saved. Connecting pauses all bots,
              because the other account has other stocks.
            </p>
            <Form action={connect}>
              <Field label="App key" name="app_key" autoComplete="off" required />
              <Field
                label="App secret"
                name="app_secret"
                type="password"
                autoComplete="off"
                required
              />
              <Button>Connect</Button>
            </Form>
          </Card>
        </>
      )}
    </>
  );
}
