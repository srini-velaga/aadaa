import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  syntheticTransactionAccounts as accounts,
  syntheticTransactions as items,
} from "../transactions/transactions.fixtures";
import type { TransactionRecord } from "../transactions/transactions.types";
import { RecentActivity } from "./recent-activity";

// Dates of another year are shown with the year.
beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-12-28T12:00") }));
afterEach(() => void vi.useRealTimers());

const shown = (change: Partial<TransactionRecord>) =>
  renderToStaticMarkup(
    <RecentActivity
      items={[
        {
          ...items[0],
          date: "2026-12-21",
          status: "posted",
          exclusion: null,
          providerCategory: "groceries",
          ...change,
        },
      ]}
      accounts={accounts}
      scope={null}
    />,
  );

it("says why a purchase with a category does not count", () => {
  expect(shown({})).toContain("Dec 21 · Groceries<");
  expect(
    shown({
      exclusion: { kind: "left_out_by_owner", counterpartAccountId: null },
    }),
  ).toContain("Dec 21 · Groceries · Not in spending, your choice<");
});

it("says where a transfer went, once", () => {
  const transfer = {
    providerCategory: "transfer",
    exclusion: {
      kind: "internal_transfer",
      counterpartAccountId: "acct-synth-savings",
    },
  } as const;
  expect(shown({ ...transfer, merchant: "Online transfer" })).toContain(
    "To Birch Rainy Day Savings<",
  );
  const unnamed = shown({ ...transfer, merchant: "" });
  expect(unnamed.match(/To Birch Rainy Day Savings/g)).toHaveLength(1);
});
