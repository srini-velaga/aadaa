import { TriangleAlert } from "lucide-react";
import { money } from "../overview/format";
import type { ExplorerState } from "./transaction-explorer.state";
import { countTransactions } from "./transactions.format";
import { SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type { MatchTotals, TransactionExclusion } from "./transactions.types";

const reasons: Record<TransactionExclusion["kind"], string> = {
  internal_transfer: "Transfers between your accounts",
  card_payment: "Card payments",
  pending: "Pending",
  unsupported_currency: "In another currency",
  uncategorized: "Waiting for a category or an answer",
  not_counted_category: "In a category that does not count",
  left_out_by_owner: "Left out by you",
};

function Excluded({ totals }: { totals: MatchTotals }) {
  const left = totals.matches - totals.counted;
  const waiting = totals.mayBeTransfers;
  if (!left && !waiting) return null;
  return (
    <details className="text-sm text-muted">
      <summary className="flex min-h-11 w-fit cursor-pointer items-center rounded-md underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
        {[
          left && `${left.toLocaleString("en-US")} not counted`,
          waiting && `${waiting.toLocaleString("en-US")} to review`,
        ]
          .filter(Boolean)
          .join(" · ")}
      </summary>
      <ul className="max-w-sm pb-2 leading-6">
        {totals.excluded.map(({ kind, count }) => (
          <li key={kind} className="flex justify-between gap-4">
            {reasons[kind]}
            <span className="tabular-nums">
              {count.toLocaleString("en-US")}
            </span>
          </li>
        ))}
        {waiting > 0 && (
          <li>
            {countTransactions(waiting)} counted here may be{" "}
            {waiting === 1 ? "a transfer" : "transfers"}. Answer under Needs
            review.
          </li>
        )}
      </ul>
    </details>
  );
}

/** What every match adds up to. Left out where the API does not say. */
export function FilteredTotals({
  state: { phase, totals, expectTotals, refresh, coverageGaps },
  hidden = false,
  onRetry,
}: {
  state: Pick<
    ExplorerState,
    "phase" | "totals" | "expectTotals" | "refresh" | "coverageGaps"
  >;
  /** Where they would not belong to the rows below. A failed update still shows. */
  hidden?: boolean;
  onRetry?: () => void;
}) {
  // The rows below should not jump when the new ones arrive.
  if (phase === "loading" && expectTotals && !hidden)
    return <div aria-hidden className="h-12 sm:h-6" />;
  if (phase !== "ready") return null;
  if (refresh === "failed")
    return (
      <div className="flex flex-wrap items-center gap-3">
        <p role="alert" className="text-sm">
          The list could not be updated.
        </p>
        <button
          type="button"
          onClick={onRetry}
          className={SECONDARY_BUTTON_CLASS}
        >
          Try again
        </button>
      </div>
    );
  if (hidden || !totals?.matches) return null;
  const amounts = [
    ["Spent", totals.spending],
    ["Income", totals.income],
    ["Net", totals.net],
  ] as const;
  return (
    <div
      aria-busy={refresh === "loading"}
      className={refresh === "loading" ? "opacity-60" : undefined}
    >
      {totals.counted ? (
        <dl
          aria-label="Totals of all matches"
          className="flex flex-wrap gap-x-6 gap-y-1"
        >
          {amounts.map(([name, amount]) => (
            <div key={name} className="sm:flex sm:items-baseline sm:gap-1.5">
              <dt className="text-sm text-muted">{name}</dt>
              <dd className="font-bold tabular-nums">
                {money(amount, totals.currency)}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm">None of these count as income or spending.</p>
      )}
      {coverageGaps.length > 0 && (
        <p className="mt-1 flex items-center gap-1.5 text-sm text-warning">
          <TriangleAlert size={14} aria-hidden className="shrink-0" />
          Partial: some transactions missing
        </p>
      )}
      <Excluded totals={totals} />
    </div>
  );
}
