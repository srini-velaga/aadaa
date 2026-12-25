import type { components } from "@finance/api-client";
import Link from "next/link";
import { useMemo, type ReactNode } from "react";
import { categories, transactionUrl } from "../../(shell)/transactions/filters";
import { formatTimestamp } from "../account-balance-card-format";
import { CashFlowChart, SpendingChart } from "../charts";
import { rankByAmount } from "../charts/charts-format";
import {
  EMPTY_TRANSACTION_FILTERS,
  UNCATEGORIZED_FILTER,
} from "../transactions/transactions.filters";
import {
  accountName,
  categoryLabel,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { money } from "./format";
import { NetWorth, NetWorthFrame } from "./net-worth";
import type { TransactionAccountOption } from "../transactions/transactions.types";

type Schema = components["schemas"];
type SignedIn = { signedIn?: boolean };
type Props<T> = { report: T; accounts: TransactionAccountOption[] | null };
const card = "rounded-3xl border border-ink/10 bg-white p-4 sm:p-6";
const link =
  "text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2";

/** The owner's own choice to leave transactions out is not a problem with the data. */
function isProblem({ code }: { code: string }) {
  return code !== "left_out_by_owner";
}

type Report = Schema["Overview"] | Schema["CashFlow"];

/** Money that only the owner's answer can bring back, so it never hides in the count. */
function PossibleCopies({ warnings }: Pick<Report, "warnings">) {
  const copies = warnings.find(({ code }) => code === "possible_copies");
  if (!copies) return null;
  return (
    <div className="rounded-2xl border border-warning bg-caution px-4 py-3 text-sm leading-6 text-warning">
      <p>{copies.message}</p>
      <Link
        href="/accounts"
        className="inline-flex min-h-11 items-center font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Answer the question on Accounts
      </Link>
    </div>
  );
}

/** These are about everything that the API sent, whatever range is on screen. */
const ABOUT_THE_RANGE = new Set([
  "change_unavailable",
  "percent_unavailable",
  "unknown_periods",
]);

function Coverage({
  report,
  accounts,
  range,
}: Props<Report> & {
  /** Its longest range, where the reader can pick a shorter one. */
  range?: string;
}) {
  const { included, total } = report.coverage;
  const unsaved = report.warnings.some(
    ({ code }) => code === "unsaved_transactions",
  );
  const copies = report.warnings.some(({ code }) => code === "possible_copies");
  const read = formatTimestamp(report.as_of);
  const oldest = "oldest_balance" in report && report.oldest_balance;
  return (
    <details className="text-sm leading-6 text-muted open:space-y-1">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
        {(included < total || copies || unsaved) && "Partial: "}
        {included} of {total} accounts included
        {copies && ", possible copies left out"}
        {unsaved && ", some transactions missing"}
      </summary>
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
            {range && ABOUT_THE_RANGE.has(warning.code) && `${range}: `}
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

function Figure({
  label,
  amount,
  href,
}: {
  label: string;
  amount: string | null;
  href?: string;
}) {
  const content = (
    <>
      <span className="block text-sm">{label}</span>
      <span className="figure block text-2xl font-medium tabular-nums">
        {money(amount)}
      </span>
    </>
  );
  return href ? (
    <Link className={link} href={href}>
      {content}
    </Link>
  ) : (
    <div>{content}</div>
  );
}

function Card({ children }: { children: ReactNode }) {
  return <div className={card}>{children}</div>;
}

function FirstStep({
  archived,
  warnings,
}: { archived: boolean } & Pick<Report, "warnings">) {
  // The hills of archived accounts follow, and a page has one colored scene.
  const Tile = archived ? Card : NetWorthFrame;
  return (
    <Tile>
      <div className="space-y-3">
        <h2 className="font-extrabold text-3xl tracking-tight">
          {archived ? "No active accounts" : "Start with an account"}
        </h2>
        <p>
          {archived && "Your accounts are archived. "}
          Add an account and its balance to see your net worth here.
        </p>
        <PossibleCopies warnings={warnings} />
        <Link
          href="/accounts"
          className="inline-flex min-h-11 items-center rounded-full bg-action px-5 font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Add an account
        </Link>
      </div>
    </Tile>
  );
}

export function Balances({
  report,
  accounts,
  signedIn = false,
}: Props<Schema["Overview"]> & SignedIn) {
  if (report.coverage.total === 0) {
    if (signedIn) {
      const past = report.history.some(({ amount }) => amount !== null);
      return (
        <>
          <FirstStep archived={past} warnings={report.warnings} />
          {past && <NetWorth report={report} />}
        </>
      );
    }
    return (
      <NetWorthFrame>
        <h2 className="font-extrabold text-3xl tracking-tight">
          No accounts yet
        </h2>
      </NetWorthFrame>
    );
  }
  return (
    <section aria-label="Balances" className="grid grid-cols-1 gap-4">
      <NetWorth report={report}>
        <PossibleCopies warnings={report.warnings} />
        <Coverage report={report} accounts={accounts} range="1Y" />
      </NetWorth>
      <div className={card + " grid grid-cols-2 gap-4"}>
        <Figure label="Assets" amount={report.assets} />
        <Figure label="Debts" amount={report.debts} />
      </div>
    </section>
  );
}

function Transfers({ report, accounts }: Props<Schema["CashFlow"]>) {
  function describe(row: Schema["LedgerRow"]) {
    return [
      date(row.posted_on),
      accountName(row.account_id, accounts),
      row.merchant,
      money(row.amount, row.currency),
    ]
      .filter(Boolean)
      .join(" · ");
  }
  return (
    <>
      {report.transfers_to_review.length > 0 && (
        <div className="space-y-2 rounded-xl bg-caution p-4 text-sm">
          <h3 className="font-semibold">Transfers to review</h3>
          {report.transfers_to_review.map(({ outflow, inflow }) => (
            <p key={outflow.id + inflow.id}>
              From {describe(outflow)}
              <br />
              To {describe(inflow)}
            </p>
          ))}
        </div>
      )}
      {report.excluded
        .filter((row) => row.reason === "one_sided_transfer")
        .map((row) => (
          <p key={row.id} className="text-sm text-warning">
            One-sided transfer left out · {describe(row)}
          </p>
        ))}
    </>
  );
}

export function CashFlow({
  report,
  accounts,
  signedIn = false,
}: Props<Schema["CashFlow"]> & SignedIn) {
  const { total, months, currency } = report;
  const monthly = useMemo(() => ({ currency, months }), [currency, months]);
  const spending = useMemo(
    () => ({
      currency,
      categories: rankByAmount(
        report.categories.map(({ category, amount }) => ({
          id: category ?? UNCATEGORIZED_FILTER,
          name: categoryLabel(category, categories),
          amount,
        })),
      ),
    }),
    [currency, report.categories],
  );
  if (report.coverage.total === 0) return null;
  const leftOut = report.warnings.find((warning) => !isProblem(warning));
  // Cash flow always returns a contiguous range, including unknown months.
  const dateFrom = months[0].period + "-01";
  const last = new Date(months[months.length - 1].period + "-01");
  last.setUTCMonth(last.getUTCMonth() + 1, 0);
  const dateTo = last.toISOString().slice(0, 10);
  function transactions(categoryId = "") {
    return transactionUrl({
      ...EMPTY_TRANSACTION_FILTERS,
      dateFrom,
      dateTo,
      categoryId,
    });
  }
  return (
    <section aria-label="Cash flow" className="space-y-4">
      <div className={card + " space-y-4"}>
        <h2 className="font-semibold text-2xl">Cash flow</h2>
        <p>
          {date(dateFrom)} to {date(dateTo)}
        </p>
        <div className="grid gap-4 sm:grid-cols-3">
          <Figure
            label="Income"
            amount={total.income}
            href={signedIn ? undefined : transactions("income")}
          />
          <Figure
            label="Spending"
            amount={total.spending}
            href={signedIn ? undefined : transactions()}
          />
          <Figure label="Net" amount={total.net} />
        </div>
        {signedIn ? (
          // Filters would stay in the address, which browsers and servers record.
          <Link
            className={link + " inline-flex min-h-11 items-center"}
            href="/transactions"
          >
            See your transactions
          </Link>
        ) : (
          <p className="text-sm text-muted">
            Spending opens all transactions for this period.
          </p>
        )}
        <PossibleCopies warnings={report.warnings} />
        {leftOut && <p className="text-sm">{leftOut.message}</p>}
        <Coverage report={report} accounts={accounts} />
        <Transfers report={report} accounts={accounts} />
      </div>
      {months.some(({ net }) => net !== null) ? (
        <CashFlowChart state="ready" data={monthly} />
      ) : (
        <CashFlowChart
          state="empty"
          message="No income or spending is known for these months yet. They appear here once an account has posted transactions in USD."
        />
      )}
      <SpendingChart state="ready" data={spending} />
      {!signedIn && spending.categories.length > 0 && (
        <div className={card}>
          <h3 id="category-links" className="font-semibold text-2xl">
            Transactions by category
          </h3>
          <ul
            aria-labelledby="category-links"
            className="mt-2 divide-y divide-ink/10"
          >
            {spending.categories.map(({ id, name, amount }) => (
              <li key={id}>
                <Link
                  className={
                    link +
                    " flex min-h-11 items-center justify-between gap-3 py-3 tabular-nums"
                  }
                  href={transactions(id)}
                >
                  <span>{name}</span>
                  <span>{money(amount)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
