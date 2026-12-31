import { ChevronRight } from "lucide-react";
import { categoryColor, fills } from "../category";
import { useCategories } from "../category-list";
import { rankByAmount, sharesOfTotal } from "../charts/charts-format";
import { money } from "../overview/format";
import { amountDirection } from "../transactions/transactions.format";
import { categoryLine, size, type Line, type Period } from "./model";

type Selection = { selected?: string; pick: (line: Line) => void };

export function RankedSpending({
  period,
  selected,
  pick,
}: Selection & { period: Period }) {
  const categories = useCategories();
  if (period.spending === null) return <p>No transactions in this period.</p>;
  const rows = rankByAmount(period.categories);
  if (!rows.length) return <p>No spending in this period.</p>;
  const amounts = rows.map((row) => row.amount);
  const shares =
    amountDirection(period.spending) === "in" &&
    !amounts.some((amount) => amountDirection(amount) === "out")
      ? sharesOfTotal(amounts, "en-US")
      : null;
  // With refunds the bars compare purchases to the largest purchase instead.
  const scale = size(shares ? period.spending : rows[0].amount);
  return (
    <ol
      aria-label="Spending by category"
      className="-mx-2.5 grid grid-cols-[1fr_auto] tabular-nums"
    >
      {rows.map(({ category, amount }, index) => {
        const line = categoryLine(category, amount, categories);
        const direction = amountDirection(amount);
        const width =
          direction === "in" && scale ? (100 * size(amount)) / scale : 0;
        return (
          <li key={line.key} className="col-span-full grid grid-cols-subgrid">
            <button
              data-line={line.key}
              aria-expanded={line.key === selected}
              onClick={() => pick(line)}
              className="col-span-full grid min-h-16 grid-cols-subgrid items-center gap-x-3 gap-y-1.5 rounded-xl px-2.5 py-2 text-left hover:bg-page aria-expanded:bg-page"
            >
              <span className="font-semibold">
                {line.name}
                {direction === "out" && " refunds"}
                {shares?.[index] && (
                  <span className="ml-1.5 text-sm font-normal text-muted">
                    {shares[index].replace(".0%", "%")}
                  </span>
                )}
              </span>
              <span className="flex items-center justify-end gap-1 text-right font-bold">
                {money(amount)}
                <ChevronRight size={16} aria-hidden className="shrink-0" />
              </span>
              <span
                aria-hidden
                className="col-span-full h-1.5 rounded-full bg-page in-aria-expanded:bg-white"
              >
                {width > 0 && (
                  <span
                    className={
                      "block h-full min-w-px rounded-full " +
                      fills[categoryColor(category)]
                    }
                    style={{ width: width + "%" }}
                  />
                )}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
