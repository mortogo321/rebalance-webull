import { Table } from "@/components/ui";
import type { Weight } from "@/lib/bots";
import { money, percent, shares } from "@/lib/format";

/** The weight as a bar, and the target as a line across it */
function Bar({ weight }: { weight: Weight }) {
  return (
    <div aria-hidden="true" className="relative h-1.5 w-28 rounded-full bg-border">
      <div
        className="h-full rounded-full bg-accent"
        // More than 100 % if the account has more in the stock than the bot may invest
        style={{ width: `${Math.min(weight.weight_bps / 100, 100)}%` }}
      />
      <div
        className="absolute -top-1 h-3.5 w-0.5 bg-ink"
        style={{ left: `${weight.target_bps / 100}%` }}
      />
    </div>
  );
}

/** What the bot saw at its last check */
export function Allocation({ weights }: { weights: Weight[] }) {
  return (
    <Table>
      <thead>
        <tr>
          <th>Stock</th>
          <th className="text-right">Shares</th>
          <th className="text-right">Price</th>
          <th className="text-right">Value</th>
          <th className="text-right">Weight</th>
          <th className="text-right">Target</th>
          <th className="pr-0">
            <span className="sr-only">Weight as a bar</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {weights.map((weight) => (
          <tr key={weight.symbol}>
            <td className="font-medium">{weight.symbol}</td>
            <td className="text-right">{shares(weight.quantity)}</td>
            <td className="text-right">{money(weight.price)}</td>
            <td className="text-right">{money(weight.value)}</td>
            <td className="whitespace-nowrap text-right">{percent(weight.weight_bps)}</td>
            <td className="whitespace-nowrap text-right text-muted">
              {percent(weight.target_bps)}
            </td>
            <td className="pr-0">
              <Bar weight={weight} />
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}
