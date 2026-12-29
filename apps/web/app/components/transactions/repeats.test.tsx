import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Payment, Recurring } from "../overview/payments";
import {
  initialExplorerState,
  syntheticTransactionCategories,
  syntheticTransactions,
  TransactionDetail,
  TransactionResults,
} from ".";
import { repeatsOf } from "./repeats";

const [template] = syntheticTransactions;
const bill = {
  ...template,
  id: "bill",
  merchant: "Synthetic Power",
  amount: "-82.00",
  status: "posted" as const,
  exclusion: null,
};
// The same name does not make it part of the series.
const lookalike = { ...bill, id: "lookalike" };
const series: Payment = {
  id: "first",
  name: "Synthetic Power",
  category: "utilities",
  rhythm: "monthly",
  amount: "82.00",
  amount_before: null,
  varies: true,
  expected: "87.13",
  last_on: "2025-12-09",
  next_on: "2026-01-09",
  stopped: false,
  dropped: false,
  a_month: "87.13",
  a_year: "1045.56",
  transactions: [
    {
      id: "bill",
      account_id: bill.accountId,
      posted_on: bill.date,
      merchant: bill.merchant,
      amount: bill.amount,
      currency: "USD",
    },
  ],
  schedule: null,
};
const list = (changes: Partial<Payment> = {}) =>
  repeatsOf({ payments: [{ ...series, ...changes }] } as Recurring);
const noop = () => {};

it("knows every payment of a schedule, also those that are not listed", () => {
  const schedule = {
    payments: ["oldest"],
    all_payments: ["bill", "older", "oldest"],
    not_payments: [],
    due_on: "2026-01-09",
    amount: null,
    stopped_on: null,
    month_day: 9,
  };
  expect([...list({ schedule }).keys()]).toEqual(["bill", "older", "oldest"]);
  expect([...list().keys()]).toEqual(["bill"]);
});

const rows = (repeats = list(), recurringOnly = false) =>
  renderToStaticMarkup(
    <TransactionResults
      state={{
        ...initialExplorerState,
        phase: "ready",
        items: [bill, lookalike],
      }}
      accounts={null}
      categories={syntheticTransactionCategories}
      repeats={repeats}
      recurringOnly={recurringOnly}
      onOpen={noop}
      onLoadMore={noop}
      onRetry={noop}
      onRemoveFilter={noop}
      onClearFilters={noop}
    />,
  );

const detail = (changes: Partial<Payment> = {}) =>
  renderToStaticMarkup(
    <TransactionDetail
      transaction={bill}
      accounts={null}
      categories={syntheticTransactionCategories}
      repeat={list(changes).get("bill")}
      onClose={noop}
    />,
  );

it("filters by exact series IDs and never matches a lookalike or dropped series", () => {
  const html = rows(list(), true);
  expect(html).toContain('data-transaction-id="bill"');
  expect(html).not.toContain("lookalike");
  expect(rows(list({ dropped: true }), true)).toContain(
    "No matching recurring payments",
  );
});

it("marks only the payments that the series lists", () => {
  // Once for wide screens and once in the line on phones, for one of the two rows.
  expect(rows().match(/Repeats <\/span>Monthly/g)).toHaveLength(2);
  expect(rows(list({ dropped: true }))).not.toContain("Repeats");
  expect(rows(repeatsOf(null))).not.toContain("Repeats");
  expect(rows(list({ stopped: true, next_on: null }))).toContain(
    "Monthly, stopped",
  );
});

it("says when the next one is due, and links to the history", () => {
  const html = detail();
  expect(html).toContain("Monthly. Next Jan 9, about $87.13");
  expect(html).toContain('href="/overview/recurring?payment=first"');
  expect(detail({ rhythm: "yearly", varies: false })).toContain(
    "Yearly, next Jan 9, $87.13",
  );
  const stopped = detail({ stopped: true, next_on: null });
  expect(stopped).toContain("Stopped, last paid Dec 9");
  expect(stopped).not.toContain("$87.13");
  expect(detail({ dropped: true })).not.toContain("Payment history");
});
