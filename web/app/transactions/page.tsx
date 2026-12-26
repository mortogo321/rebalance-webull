import type { Metadata } from "next";
import { AutoRefresh } from "@/components/auto-refresh";
import { Time } from "@/components/time";
import { Badge, ButtonLink, Card, Table } from "@/components/ui";
import { filledShares, money } from "@/lib/format";
import { getTransactions, type Transaction } from "@/lib/transactions";

export const metadata: Metadata = { title: "Transactions" };

function Row({ transaction }: { transaction: Transaction }) {
  const { bot_name, key_hint, reason, error } = transaction;
  return (
    <tr>
      <td className="min-w-28 sm:whitespace-nowrap">
        <Time value={transaction.finished_at} />
      </td>
      <td className="min-w-48">
        <span className="font-medium">
          {transaction.side === "buy" ? "Buy" : "Sell"} {transaction.symbol}
        </span>
        {error && <p className="text-xs text-negative">{error}</p>}
        <p className="text-xs text-muted">
          {bot_name} · {key_hint ? `Webull …${key_hint}` : "Paper money"} · {reason}
        </p>
      </td>
      <td className="whitespace-nowrap text-right">{filledShares(transaction)}</td>
      <td className="text-right">{transaction.price === null ? "–" : money(transaction.price)}</td>
      <td className="text-right">
        {transaction.amount === null ? "–" : money(transaction.amount)}
      </td>
      <td className="pr-0 text-right">
        <Badge status={transaction.status} />
      </td>
    </tr>
  );
}

export default async function Page({ searchParams }: PageProps<"/transactions">) {
  const text = String((await searchParams).page);
  const page = /^[1-9]\d{0,5}$/.test(text) ? Number(text) : 1;
  const { transactions, hasOlder } = await getTransactions(page);
  return (
    <>
      {/* On the other pages, new transactions would move the rows while somebody reads them */}
      {page === 1 && <AutoRefresh />}
      <h1 className="text-xl font-semibold">Transactions</h1>
      <Card title="All orders that are done">
        {transactions.length > 0 ? (
          <Table>
            <thead>
              <tr>
                <th>Time</th>
                <th>Order</th>
                <th className="text-right">Shares</th>
                <th className="text-right">Price</th>
                <th className="text-right">Amount</th>
                <th className="pr-0 text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {transactions.map((transaction) => (
                <Row key={transaction.id} transaction={transaction} />
              ))}
            </tbody>
          </Table>
        ) : (
          <p className="text-muted">
            {page === 1 ? "Your bots have not traded yet." : "There are no older transactions."}
          </p>
        )}
        {(page > 1 || hasOlder) && (
          <nav className="flex justify-end gap-2" aria-label="Pages">
            {page > 1 && (
              <ButtonLink href={`/transactions?page=${page - 1}`} variant="secondary">
                Newer
              </ButtonLink>
            )}
            {hasOlder && (
              <ButtonLink href={`/transactions?page=${page + 1}`} variant="secondary">
                Older
              </ButtonLink>
            )}
          </nav>
        )}
      </Card>
    </>
  );
}
