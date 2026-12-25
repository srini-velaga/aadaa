import { expect, it } from "vitest";
import { accountTotals, type TotalsAccount } from "./totals";

const day = "2026-01-01";
function account(
  id: string,
  kind: TotalsAccount["kind"],
  amount: string | null,
  rest: Partial<TotalsAccount> = {},
): TotalsAccount {
  const balance = { amount, currency: "USD", as_of: day };
  return { id, name: id, kind, archived_at: null, balance, ...rest };
}
const accounts = [
  account("card", "credit_card", "642.18"),
  account("checking", "checking", "4285.50"),
  account("savings", "savings", "0.00"),
  account("vacation", "savings", null),
  account("brokerage", "investment", "17786.20"),
];
const report = {
  assets: "22071.70",
  debts: "642.18",
  coverage: {
    included: 4,
    total: 5,
    unavailable: ["vacation"],
    unsupported: [],
  },
};

it("splits what the overview counts, and leaves out what it does", () => {
  const { groups, sides } = accountTotals(accounts, report);
  expect(
    groups.map(({ name, sum, accounts: rows }) => [
      name,
      sum,
      rows.map(({ id }) => id),
    ]),
  ).toEqual([
    ["Cash", "4285.50", ["checking", "savings", "vacation"]],
    ["Investments", "17786.20", ["brokerage"]],
    ["Cards and loans", "642.18", ["card"]],
  ]);
  expect(sides?.assets.map(({ id }) => id)).toEqual([
    "checking",
    "savings",
    "brokerage",
  ]);
  expect(sides?.debts.map(({ id }) => id)).toEqual(["card"]);
});

it("has no sums without the overview, or where the two do not agree", () => {
  for (const other of [
    null,
    { ...report, assets: "22071.71" },
    { ...report, debts: null },
    // The accounts were read before one of them was added.
    { ...report, coverage: { ...report.coverage, included: 5, total: 6 } },
  ]) {
    const { groups, sides } = accountTotals(accounts, other);
    expect(sides).toBeNull();
    expect(groups.map(({ sum }) => sum)).toEqual([null, null, null]);
  }
});

it("keeps archived accounts in the list and out of the sums", () => {
  const old = account("old", "cash", "10", { archived_at: day });
  const { groups, sides } = accountTotals([old, ...accounts], report);
  expect(groups[0].sum).toBe("4285.50");
  // They come last, whatever their place in the list.
  expect(groups[0].accounts.at(-1)).toBe(old);
  expect(sides?.assets).toHaveLength(3);
});

it("does not call a group zero when nothing in it is known", () => {
  const { groups } = accountTotals([accounts[3], accounts[4]], {
    assets: "17786.2",
    debts: "0",
    coverage: { ...report.coverage, included: 1, total: 2 },
  });
  expect(groups.map(({ name, sum }) => [name, sum])).toEqual([
    ["Cash", null],
    ["Investments", "17786.20"],
  ]);
});
