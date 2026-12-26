import { Time } from "@/components/time";
import { Badge, Table } from "@/components/ui";
import type { Order, Run } from "@/lib/bots";
import { money, shares } from "@/lib/format";

function OrderRow({ order }: { order: Order }) {
  const isPartial = order.filled_quantity !== order.quantity && order.status !== "open";
  return (
    <tr>
      <td className="font-medium">
        {order.side === "buy" ? "Buy" : "Sell"} {order.symbol}
        {order.error && <p className="text-xs font-normal text-negative">{order.error}</p>}
      </td>
      <td className="text-right">
        {isPartial && `${shares(order.filled_quantity)} of `}
        {shares(order.quantity)}
      </td>
      <td className="text-right">{order.price === null ? "–" : money(order.price)}</td>
      <td className="pr-0 text-right">
        <Badge status={order.status} />
      </td>
    </tr>
  );
}

/** What the bot did, and why */
export function RunList({ runs }: { runs: Run[] }) {
  return (
    <ul className="space-y-8">
      {runs.map((run) => (
        <li key={run.id} className="space-y-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Badge status={run.status} />
            <span className="font-medium">
              <Time value={run.started_at} />
            </span>
            <span className="text-muted">{run.reason}</span>
          </div>
          {run.orders.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <th>Order</th>
                  <th className="text-right">Shares</th>
                  <th className="text-right">Price</th>
                  <th className="pr-0 text-right">Status</th>
                </tr>
              </thead>
              <tbody>
                {run.orders.map((order) => (
                  <OrderRow key={order.id} order={order} />
                ))}
              </tbody>
            </Table>
          )}
          {Object.entries(run.skipped).map(([symbol, reason]) => (
            <p key={symbol} className="text-xs text-muted">
              No order for {symbol}: {reason}
            </p>
          ))}
        </li>
      ))}
    </ul>
  );
}
