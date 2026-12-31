import type { components } from "@finance/api-client";
import { AccountsLink } from "../accounts/sheet-state";
import type { ReactNode } from "react";
import { formatTimestamp } from "../account-format";
import {
  accountName,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import type { TransactionAccountOption } from "../transactions/transactions.types";

type Schema = components["schemas"];
type Report = Schema["Overview"] | Schema["CashFlow"];

/** Null when the names are not known. */
export type AccountNames =
  readonly (TransactionAccountOption & { kind?: string })[] | null;

/** The owner's own choice to leave transactions out is not a problem with the data. */
export function isProblem({ code }: { code: string }) {
  return code !== "left_out_by_owner";
}

/** Money that only the owner's answer can bring back, so it never hides in the count. */
export function PossibleCopies({ warnings }: Pick<Report, "warnings">) {
  const copies = warnings.find(({ code }) => code === "possible_copies");
  if (!copies) return null;
  return (
    <div className="rounded-2xl border border-warning bg-caution px-4 py-3 text-sm leading-6 text-warning">
      <p>{copies.message}</p>
      <AccountsLink className="inline-flex min-h-11 items-center font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2">
        Answer the question
      </AccountsLink>
    </div>
  );
}

/** These are about the change over the period, so a figure of one day leaves them out. */
export const ABOUT_THE_RANGE = new Set([
  "change_unavailable",
  "percent_unavailable",
  "unknown_periods",
]);

/** How many accounts the figures include, starting with "Partial" where some are missing. */
export function coverageText({
  coverage: { included, total },
  warnings,
}: Pick<Report, "coverage" | "warnings">) {
  const unsaved = warnings.some(({ code }) => code === "unsaved_transactions");
  const copies = warnings.some(({ code }) => code === "possible_copies");
  return [
    included < total || copies || unsaved ? "Partial: " : "",
    `${included} of ${total} accounts included`,
    copies ? ", possible copies left out" : "",
    unsaved ? ", some transactions missing" : "",
  ].join("");
}

export function Coverage({
  report,
  accounts,
  summary = coverageText(report),
  children,
}: {
  report: Report;
  accounts: AccountNames;
  /** What it says while it is closed. */
  summary?: string;
  /** What else there is to know, before the rest. */
  children?: ReactNode;
}) {
  const read = formatTimestamp(report.as_of);
  const oldest = "oldest_balance" in report && report.oldest_balance;
  return (
    <details className="text-sm leading-6 text-muted open:space-y-1">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
        {summary}
      </summary>
      {children}
      {oldest && <p>Oldest included balance {date(oldest)}</p>}
      {read && (
        <p>
          Read <time dateTime={read.dateTime}>{read.label}</time>
        </p>
      )}
      {report.warnings
        .filter(({ code }) => isProblem({ code }) && code !== "possible_copies")
        .map((warning) => (
          <p key={warning.code} className="text-warning">
            {warning.message}
            {warning.account_ids.length > 0 && (
              <span className="block min-h-lh">
                {accounts && (
                  <>
                    Accounts:{" "}
                    {warning.account_ids
                      .map((id) => accountName(id, accounts))
                      .join(", ")}
                  </>
                )}
              </span>
            )}
          </p>
        ))}
    </details>
  );
}
