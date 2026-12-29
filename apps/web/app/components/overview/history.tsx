import {
  dayLabel,
  magnitude,
  periodName,
  size,
  wholeDollars,
} from "../cash-flow-view/model";
import { categoryColor, fills } from "../category";
import { formatTransactionDate } from "../transactions/transactions.format";
import { rhythmNames } from "../transactions/repeats";
import { price, type Payment } from "./payments";

/** How many payments of each rhythm the history draws. */
const drawn = {
  weekly: 6,
  every_two_weeks: 6,
  monthly: 8,
  quarterly: 4,
  twice_a_year: 4,
  yearly: 3,
} as const;
export function schedule({ rhythm, next_on, last_on }: Payment) {
  if (!next_on) return "Stopped, last paid " + dayLabel(last_on);
  const name = rhythm === "monthly" ? "" : rhythmNames[rhythm];
  return (name ? name + ", next " : "Next ") + dayLabel(next_on);
}
function label(date: string, rhythm: Payment["rhythm"]) {
  if (rhythm === "yearly") return date.slice(0, 4);
  if (rhythm === "weekly" || rhythm === "every_two_weeks")
    return dayLabel(date);
  const month = periodName(date.slice(0, 7), true).slice(0, 3);
  return rhythm === "monthly" ? month : month + " ’" + date.slice(2, 4);
}
export function History({ payment }: { payment: Payment }) {
  const { rhythm, transactions, varies, category } = payment;
  const rows = transactions.slice(0, drawn[rhythm]).reverse();
  const high = Math.max(...rows.map((row) => size(row.amount)), 0.01);
  const color = categoryColor(category);
  return (
    <ul
      aria-label="Past payments"
      className="flex max-w-160 items-end gap-1 @max-[15rem]:grid @max-[15rem]:grid-cols-3 @min-[32rem]:gap-2.5"
    >
      {rows.map(({ amount, posted_on, id }, i) => {
        const last = i === rows.length - 1;
        const cost = price(magnitude(amount));
        // Eight different amounts side by side have no room for cents on a phone.
        const short = varies ? wholeDollars(magnitude(amount)) : cost;
        const changed = !i || cost !== price(magnitude(rows[i - 1].amount));
        return (
          <li
            key={id}
            aria-label={formatTransactionDate(posted_on) + ": " + cost}
            className="min-w-0 flex-1 text-center text-xs wrap-anywhere last:font-bold"
          >
            <span aria-hidden="true">
              {(last || changed || varies) && (
                <span className="mb-1 flex justify-center whitespace-nowrap">
                  <span className="@max-[32rem]:hidden">{cost}</span>
                  <span className="@min-[32rem]:hidden">{short.slice(1)}</span>
                </span>
              )}
              <span
                className={
                  "block rounded-t-[5px] forced-colors:border " +
                  (last
                    ? fills[color]
                    : color === "other"
                      ? "bg-stone"
                      : fills[color] + " opacity-45")
                }
                style={{ height: Math.max(3, (size(amount) / high) * 56) }}
              />
              <span className="mt-1 block">{label(posted_on, rhythm)}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}
