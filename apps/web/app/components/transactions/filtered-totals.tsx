import { ChevronDown, TriangleAlert } from "lucide-react";
import { isZeroDecimalString } from "../manual-accounts/manual-accounts.validation";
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

const TILE = "rounded-[1.25rem] bg-mint text-ink";

/** What was spent, received or refunded, without the parts that are zero. */
function headline({
  counted,
  spending,
  income,
  currency,
  excluded,
}: MatchTotals) {
  if (!counted) {
    const [only, ...others] = excluded;
    if (only && !others.length) {
      if (only.kind === "pending") return "Nothing posted yet";
      if (only.kind === "internal_transfer")
        return "Only moved between your accounts";
      if (only.kind === "card_payment") return "Only card payments";
    }
    return "None of these count as income or spending";
  }
  const parts = [];
  if (spending !== null && !isZeroDecimalString(spending))
    parts.push(
      spending.startsWith("-")
        ? `${money(spending.slice(1), currency)} refunded`
        : `${money(spending, currency)} spent`,
    );
  if (income !== null && !isZeroDecimalString(income))
    parts.push(
      income.startsWith("-")
        ? `${money(income.slice(1), currency)} of income returned`
        : `${money(income, currency)} received`,
    );
  // Purchases and refunds that cancel out are a known zero.
  return parts.join(" · ") || `${money("0", currency)} spent`;
}

function describe({ matches, excluded, mayBeTransfers }: MatchTotals) {
  const count = (...kinds: TransactionExclusion["kind"][]) =>
    excluded.reduce(
      (sum, { kind, count }) => (kinds.includes(kind) ? sum + count : sum),
      0,
    );
  const pending = count("pending");
  const moved = count("internal_transfer", "card_payment");
  const others = excluded.reduce((sum, { count }) => sum + count, 0);
  const rest = others - pending - moved;
  const number = (value: number, word: string) =>
    value > 0 && `${value.toLocaleString("en-US")} ${word}`;
  return [
    countTransactions(matches),
    number(pending, "pending"),
    number(moved, "moved"),
    number(rest, "not counted"),
    number(mayBeTransfers, "to review"),
  ]
    .filter(Boolean)
    .join(" · ");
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
    return <div aria-hidden className={`h-17 opacity-60 ${TILE}`} />;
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
  const { counted, spending, income, net, currency, excluded } = totals;
  const waiting = totals.mayBeTransfers;
  const amounts = [
    ["Spent", spending],
    ["Income", income],
    ["Net", net],
  ] as const;
  return (
    <div
      role="group"
      aria-label="Totals of all matches"
      aria-busy={refresh === "loading"}
      className={refresh === "loading" ? "opacity-60" : undefined}
    >
      <details className={`group ${TILE}`}>
        <summary className="flex min-h-17 cursor-pointer list-none items-center justify-between gap-3 rounded-[1.25rem] px-5 py-2.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink [&::-webkit-details-marker]:hidden">
          <span className="min-w-0">
            <strong className="block text-lg leading-6 font-bold tracking-tight tabular-nums">
              {headline(totals)}
            </strong>
            <span className="block text-sm">{describe(totals)}</span>
            {coverageGaps.length > 0 && (
              <span className="flex items-center gap-1.5 text-sm">
                <TriangleAlert size={14} aria-hidden className="shrink-0" />
                Partial: some transactions missing
              </span>
            )}
          </span>
          <ChevronDown
            size={18}
            aria-hidden
            className="shrink-0 group-open:rotate-180"
          />
        </summary>
        <div className="max-w-md px-5 pb-4 text-sm leading-6">
          {counted > 0 && (
            <>
              <dl>
                {amounts.map(([name, amount]) => (
                  <div key={name} className="flex justify-between gap-4">
                    <dt>{name}</dt>
                    <dd className="font-semibold tabular-nums">
                      {money(amount, currency)}
                    </dd>
                  </div>
                ))}
              </dl>
              <p>Refunds lower what you spent.</p>
            </>
          )}
          {excluded.length > 0 && (
            <>
              <p className="mt-2 font-semibold">Not counted</p>
              <ul>
                {excluded.map(({ kind, count }) => (
                  <li key={kind} className="flex justify-between gap-4">
                    {reasons[kind]}
                    <span className="tabular-nums">
                      {count.toLocaleString("en-US")}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {waiting > 0 && (
            <p className="mt-2">
              {countTransactions(waiting)} counted here may be{" "}
              {waiting === 1 ? "a transfer" : "transfers"}. Answer under Needs
              review.
            </p>
          )}
        </div>
      </details>
    </div>
  );
}
