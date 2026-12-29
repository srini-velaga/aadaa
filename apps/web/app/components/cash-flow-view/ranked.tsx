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
      className="grid grid-cols-[1fr_auto_auto] tabular-nums"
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
              className="col-span-full grid min-h-16 grid-cols-subgrid items-center gap-x-2 gap-y-1 rounded-xl py-2 text-left hover:bg-page aria-expanded:bg-page sm:gap-x-5 sm:px-3"
            >
              <span className="font-semibold">
                {line.name}
                {direction === "out" && " refunds"}
              </span>
              <span className="text-right text-sm text-muted">
                {shares?.[index]?.replace(".0%", "%")}
              </span>
              <span className="flex items-center justify-end gap-1 text-right font-bold">
                {money(amount)}
                <ChevronRight size={16} aria-hidden className="shrink-0" />
              </span>
              <span
                aria-hidden
                className="col-span-full h-2 rounded-full bg-page"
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

export function RankedFlow({
  left,
  right,
  selected,
  pick,
}: Selection & { left: Line[]; right: Line[] }) {
  return (
    <div className="space-y-4 min-[700px]:hidden">
      {[right, left].map((side, i) => (
        <section key={i}>
          <h3 className="text-sm text-muted">
            {i ? "Money in" : "Where it went"}
          </h3>
          <ul>
            {side.map((line) => {
              const content = (
                <>
                  <span>{line.name}</span>
                  <strong className="text-right tabular-nums">
                    {money(line.amount)}
                  </strong>
                </>
              );
              const layout =
                "flex min-h-11 w-full items-center justify-between gap-3 text-left";
              return (
                <li key={line.key}>
                  {line.category || line.items ? (
                    <button
                      className={
                        layout +
                        " rounded-xl hover:bg-on-ink-control aria-expanded:bg-on-ink-raised"
                      }
                      data-line={line.key}
                      aria-expanded={line.key === selected}
                      onClick={() => pick(line)}
                    >
                      {content}
                    </button>
                  ) : (
                    <div className={layout}>{content}</div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
