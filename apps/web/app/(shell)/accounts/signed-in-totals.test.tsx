import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { SignedInTotals } from "./signed-in-totals";
import { waitingForBank } from "./with-bank-accounts";

function row(
  id: string,
  accountType: ManualAccountRecord["accountType"],
  amount: string | null,
  changes: Partial<ManualAccountRecord> = {},
): ManualAccountRecord {
  return {
    id,
    name: `Synthetic ${id}`,
    classification: accountType === "credit_card" ? "debt" : "asset",
    accountType,
    currency: "USD",
    currentBalance: { amount, currency: "USD", asOfDate: "2026-01-01" },
    balanceHistory: [],
    archivedAt: null,
    ...changes,
  };
}

const accounts = [
  row("checking", "checking", "250.00"),
  row("ira", "investment", "750.00", { readOnly: true }),
  row("card", "credit_card", "40.00"),
  row("old", "savings", "9.00", { archivedAt: "2025-05-05" }),
];

const report = {
  assets: "1000.00",
  debts: "40.00",
  coverage: { included: 3, total: 3, unavailable: [], unsupported: [] },
  warnings: [],
};

function render(shown: unknown, rows: ManualAccountRecord[] = accounts) {
  const totals = { shown, retry: () => {} } as Parameters<
    typeof SignedInTotals
  >[0]["totals"];
  return renderToStaticMarkup(
    <SignedInTotals accounts={rows} totals={totals} />,
  );
}

it("draws what the owner has and owes", () => {
  const html = render({ accounts, report });
  expect(html).toContain("in 2 accounts, as of Jan 1, 2026");
  expect(html).toContain("75%");
  expect(html).toContain("You owe $40.00");
  expect(html).toContain("3 of 3 accounts included");
});

it("keeps the figures from before until the new ones are read", () => {
  const changed = accounts.map((account) =>
    account.id === "checking"
      ? {
          ...account,
          currentBalance: { ...account.currentBalance!, amount: "1" },
        }
      : account,
  );
  expect(render({ accounts, report }, changed)).toContain("75%");
});

it("says when totals are partial, load or fail, and draws none for no accounts", () => {
  const partial = {
    ...report,
    coverage: { ...report.coverage, included: 2, total: 3 },
  };
  expect(render({ accounts, report: partial })).toContain(
    "Partial: 2 of 3 accounts included",
  );
  expect(render(undefined)).toContain("Loading totals");
  expect(render({ accounts, report: null })).toContain(
    "Totals could not be loaded",
  );
  expect(render({ accounts, report }, [accounts[3]])).toBe("");
});

it("counts a typed-in account until its bank's has a balance", () => {
  const bank = row("bank", "savings", null, {
    readOnly: true,
    currentBalance: null,
  });
  const mine = accounts.map((one) =>
    one.id === "old" ? { ...one, continuedBy: "bank" } : one,
  );
  const waits = (changes: Partial<ManualAccountRecord>) => [
    ...waitingForBank([...mine, { ...bank, ...changes }]),
  ];
  expect(waits({})).toEqual([["old", "bank"]]);
  const balance = { amount: "9.50", currency: "USD", asOfDate: "2026-01-02" };
  expect(waits({ balanceHistory: [balance] })).toEqual([]);
  // Archived too, both have ended.
  expect(waits({ archivedAt: "2026-01-03" })).toEqual([]);

  const counted = {
    ...report,
    assets: "1009.00",
    coverage: { ...report.coverage, included: 4, total: 4 },
  };
  const unrelated = [...accounts, bank];
  expect(render({ accounts: unrelated, report: counted })).toContain(
    "do not match",
  );
  // What was read before stays right after the bank's balance has arrived.
  const html = render({ accounts: [...mine, bank], report: counted }, [
    ...mine,
    { ...bank, currentBalance: balance, balanceHistory: [balance] },
  ]);
  expect(html).toContain("in 3 accounts");
  expect(html).not.toContain("do not match");
});
