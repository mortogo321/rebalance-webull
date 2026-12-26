import Link from "next/link";
import { Card, Table } from "@/components/ui";
import { ApiError, callApi } from "@/lib/api";
import type { Connection } from "@/lib/connection";
import { money, shares } from "@/lib/format";

interface Account {
  total: string;
  cash: string;
  positions: { symbol: string; quantity: string; price: string; value: string }[];
}

async function loadAccount(): Promise<Account | ApiError> {
  try {
    return await callApi<Account>("GET", "/account");
  } catch (error) {
    if (error instanceof ApiError) {
      return error;
    }
    throw error;
  }
}

/** What is in the account right now. Webull can need some seconds for this. */
export async function AccountCard() {
  const [connection, account] = await Promise.all([
    callApi<Connection | null>("GET", "/connection"),
    loadAccount(),
  ]);
  return (
    <Card
      title="Account"
      extra={
        <Link href="/connection" prefetch={false} className="text-sm text-accent underline">
          {connection ? `Webull test account …${connection.key_hint}` : "Paper money"}
        </Link>
      }
    >
      {account instanceof ApiError ? (
        <p className="text-negative">{account.message}</p>
      ) : (
        <>
          <dl className="flex flex-wrap gap-x-12 gap-y-4 tabular-nums">
            <div>
              <dt className="text-xs text-muted">Total</dt>
              <dd className="text-xl font-semibold">{money(account.total)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Cash</dt>
              <dd className="text-xl font-semibold">{money(account.cash)}</dd>
            </div>
          </dl>
          {account.positions.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <th>Stock</th>
                  <th className="text-right">Shares</th>
                  <th className="text-right">Price</th>
                  <th className="pr-0 text-right">Value</th>
                </tr>
              </thead>
              <tbody>
                {account.positions.map((position) => (
                  <tr key={position.symbol}>
                    <td className="font-medium">{position.symbol}</td>
                    <td className="text-right">{shares(position.quantity)}</td>
                    <td className="text-right">{money(position.price)}</td>
                    <td className="pr-0 text-right">{money(position.value)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </>
      )}
    </Card>
  );
}
