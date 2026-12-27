import { useState } from "react";
import {
  countTransactions,
  formatTransactionAmount,
  formatTransactionDate,
} from "./transactions.format";
import {
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type { RulePreview } from "./transactions.types";

/** The rest is one press away, so that the buttons stay near on a phone. */
const FIRST = 5;

/** What a keyword matches, and which of it would get the category. */
export function RuleMatches({
  preview,
  label,
  past,
  startedFrom,
  checking,
}: {
  preview: RulePreview;
  /** Of the chosen category. */
  label: string;
  /** Whether past transactions would change too. */
  past: boolean;
  /** The transaction whose details are open. It always gets the category. */
  startedFrom: string;
  /** While these belong to an earlier keyword. */
  checking: boolean;
}) {
  const [all, setAll] = useState(false);
  const { matches, changes, transactions, parties, examples } = preview;
  const shown = all ? transactions : transactions.slice(0, FIRST);
  const others = matches - 1;
  const stay = matches - changes;
  return (
    <div className={checking ? "opacity-60" : ""}>
      {parties > 1 ? (
        <div className={`${NOTICE_BOX_CLASS} mt-4`}>
          <p>
            <span className="font-medium">
              This matches {parties.toLocaleString("en-US")} different people or
              merchants
            </span>
            , such as {examples.map((name) => `“${name}”`).join(", ")}. All of
            them would be {label}. Add a name to the keyword to pick only one.
          </p>
        </div>
      ) : null}
      <p className="mt-4 text-sm leading-6 font-medium text-ink">
        {past
          ? `${countTransactions(matches)} contain${matches === 1 ? "s" : ""} it. ${
              changes === matches
                ? matches === 1
                  ? `It changes to ${label}.`
                  : `All of them change to ${label}.`
                : `${changes.toLocaleString("en-US")} change${changes === 1 ? "s" : ""} to ${label}.`
            }`
          : others
            ? `This one and new ones will be ${label}. ${countTransactions(others)} from before ${others === 1 ? "stays" : "stay"} as ${others === 1 ? "it is" : "they are"}.`
            : `This one and new ones will be ${label}.`}
      </p>
      {past && stay > 0 ? (
        <p className="mt-1 text-sm leading-6 text-muted">
          The others stay as they are. They already have this category, you set
          them yourself, a longer keyword decides, or your bank calls them
          income, a transfer or a card payment.
        </p>
      ) : null}
      <ul
        aria-label="Transactions that contain the keyword"
        className="mt-3 divide-y divide-ink/10 rounded-2xl bg-white px-4"
      >
        {shown.map((match) => {
          const changing = past
            ? match.changes
            : match.id === startedFrom && match.changes;
          return (
            <li key={match.id} className="flex justify-between gap-3 py-2.5">
              <div className="min-w-0">
                <p className="text-sm text-ink">{match.merchant}</p>
                <p className="text-xs leading-5 text-muted">
                  {formatTransactionDate(match.date)}
                  {match.id === startedFrom ? ", this one" : ""}
                  {changing ? "" : ", stays as it is"}
                </p>
              </div>
              <p className="shrink-0 text-sm text-ink tabular-nums">
                {formatTransactionAmount(match.amount, match.currency) ??
                  "Amount unavailable"}
              </p>
            </li>
          );
        })}
      </ul>
      {transactions.length > FIRST ? (
        <button
          type="button"
          aria-expanded={all}
          onClick={() => setAll(!all)}
          className={`${SECONDARY_BUTTON_CLASS} mt-3`}
        >
          {all
            ? "Show fewer"
            : matches > transactions.length
              ? `Show ${transactions.length} of ${matches.toLocaleString("en-US")}`
              : `Show all ${matches}`}
        </button>
      ) : null}
      {all && matches > transactions.length ? (
        <p className="mt-3 text-sm leading-6 text-muted">
          To see every one, close this and search the list for the keyword.
        </p>
      ) : null}
    </div>
  );
}
