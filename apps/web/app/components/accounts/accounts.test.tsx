import type { components } from "@finance/api-client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { AccountsTile, currentAccounts } from "../overview/accounts-tile";
import { Groups } from "./accounts";

type Account = components["schemas"]["DemoAccount"];
const card: Account = {
  name: "Rewards",
  id: "1",
  kind: "credit_card",
  archived_at: null,
  currency: "USD",
  institution_name: null,
  source: "synthetic",
  balance: {
    amount: "642.18",
    currency: "USD",
    as_of: "2026-01-01",
    observed_at: "2026-01-02T12:00:00Z",
    note: null,
  },
};

const report: components["schemas"]["Overview"] = {
  currency: "USD",
  as_of: "2026-01-02T12:00:00Z",
  day: "2026-01-02",
  oldest_balance: "2026-01-01",
  net_worth: "-642.18",
  assets: "0",
  debts: "642.18",
  change: { since: "2025-01-31", baseline: null, amount: null, percent: null },
  interval: "month",
  estimated_history: null,
  history: [],
  coverage: { included: 1, total: 1, unavailable: [], unsupported: [] },
  warnings: [],
};

const render = (accounts: Account[], overview: typeof report | null = null) =>
  renderToStaticMarkup(<Groups accounts={accounts} report={overview} />);

const tile = (
  accounts: Account[],
  overview: typeof report | null,
  signedIn = false,
) =>
  renderToStaticMarkup(
    <AccountsTile
      accounts={accounts}
      report={overview}
      links={
        signedIn ? { openTransactions: vi.fn(), openInvestment: vi.fn() } : {}
      }
      signedIn={signedIn}
    />,
  );

it("groups accounts, folds archived ones and rounds to cents without a float", () => {
  const wallet: Account = {
    ...card,
    id: "2",
    name: "Wallet",
    kind: "cash",
    archived_at: "2026-01-03T12:00:00Z",
    balance: { ...card.balance!, amount: "-9007199254740993.125" },
  };
  const html = render([card, wallet], report);
  expect(html).toMatch(
    /Cards and loans.*Rewards.*Credit card.*\$642.18 owed.*Jan 1, 2026.*<details.*Archived accounts \(1\).*Wallet.*Cash · Archived · Not in the totals/,
  );
  expect(html).toContain("-$9,007,199,254,740,993.13");
  expect(html).not.toMatch(/<button|<a /);
});

it.each([
  ["loan", "-5.20", "$5.20 credit in your favor"],
  ["credit_card", "0.00", "$0.00"],
  ["mortgage", "12", "$12.00 owed"],
  ["other_debt", "-0.00", "$0.00"],
] as const)("describes %s with %s", (kind, amount, label) => {
  const html = render([
    { ...card, kind, balance: { ...card.balance!, amount } },
  ]);
  expect(html).toContain(">" + label + "<");
});

it("distinguishes an unknown entry from no entry", () => {
  const missing = render([{ ...card, balance: null }]);
  expect(missing).toContain("Unavailable");
  expect(missing).not.toMatch(/<time|\$|owed/);
  const unknown = render([
    { ...card, balance: { ...card.balance!, amount: null } },
  ]);
  expect(unknown).toMatch(/Unavailable.*Unknown on .*Jan 1, 2026/);
  expect(unknown).not.toMatch(/\$|owed|As of/);
});

function text(html: string) {
  return html
    .replace(/<span class="text-\[0\.5em\]">/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ");
}

const checking: Account = {
  ...card,
  id: "2",
  name: "Main checking",
  kind: "checking",
  balance: { ...card.balance!, amount: "4285.50" },
};
const brokerage: Account = {
  ...card,
  id: "3",
  name: "Brokerage",
  kind: "investment",
  balance: { ...card.balance!, amount: "17786.20", as_of: "2025-12-31" },
};
const vacation: Account = {
  ...card,
  id: "4",
  name: "Vacation",
  kind: "savings",
  balance: { ...card.balance!, amount: null },
};
const all = [card, checking, brokerage, vacation];
const totals = {
  ...report,
  assets: "22071.70",
  coverage: { included: 3, total: 4, unavailable: ["4"], unsupported: [] },
};

it("lists what counts now in one line each, with older dates on their own rows", () => {
  const words = text(tile(all, totals, true));
  expect(words).toContain(
    "Main checking Checking · As of Jan 1 $4,285.50 Vacation Savings · As of Jan 1 Unavailable Brokerage Investment · As of Dec 31, 2025 $17,786.20 Rewards Credit card · Owed · As of Jan 1 $642.18",
  );
  // A few rows need no groups, and none says the day of the report again.
  expect(words).not.toMatch(/Cards and loans|22,071/);
  const today = { ...totals, day: "2026-01-01" };
  expect(text(tile([checking], today, true))).toContain(
    "Main checking Checking $4,285.50",
  );
});

it("says in words what is owed, and when it is a credit", () => {
  const credit = { ...card, balance: { ...card.balance!, amount: "-5.20" } };
  const paid = { ...card, balance: { ...card.balance!, amount: "0.00" } };
  const day = { ...report, day: "2026-01-01" };
  expect(text(tile([credit], day))).toContain(
    "Credit card · Credit in your favor $5.20",
  );
  expect(text(tile([paid], day))).toContain("Credit card $0.00");
});

it("leads each account to its own activity, and never names it in a private address", () => {
  const demo = tile([checking, brokerage], totals);
  expect(demo).toContain('href="/transactions?account_id=2"');
  expect(demo).toContain('href="/investments?account_id=3"');
  expect(demo).not.toContain("Add account");
  const signedIn = tile([checking, brokerage], totals, true);
  expect(signedIn).toContain('href="/transactions"');
  expect(signedIn).toContain('href="/investments"');
  expect(signedIn).not.toContain("account_id");
  expect(signedIn).toContain("Add account");
  expect(signedIn).toContain("Manage banks &amp; accounts");
});

it("groups more than six accounts, with a sum only where there are several", () => {
  const rows = Array.from({ length: 80 }, (_, i) => ({
    ...checking,
    id: String(i),
    name: "A".repeat(95) + i,
  }));
  const html = tile([...rows, card], null);
  expect(html.match(/<li>/g)).toHaveLength(81);
  expect(html).toContain(rows[79].name);
  expect(html.match(/<h3/g)).toHaveLength(2);
});

it("leaves foreign balances in their own currency outside the total", () => {
  const euro = {
    ...checking,
    name: "Travel",
    id: "euro",
    currency: "EUR",
    balance: { ...checking.balance!, currency: "EUR", amount: "50" },
  };
  const html = tile([checking, euro], {
    ...totals,
    assets: "4285.50",
    debts: "0",
    day: "2026-01-01",
    coverage: { included: 1, total: 2, unavailable: [], unsupported: ["euro"] },
  });
  expect(text(html)).toContain(
    "Travel Checking · Not in net worth · EUR €50.00",
  );
});

it("hides archived accounts, except one that counts until its bank has a balance", () => {
  const old = { ...checking, id: "old", archived_at: "2026-01-01T00:00:00Z" };
  const next = { ...checking, id: "next", balance: null };
  const ids = (...given: Parameters<typeof currentAccounts>) =>
    currentAccounts(...given).map(({ id }) => id);
  expect(ids([old, card])).toEqual(["1"]);
  expect(ids([{ ...old, continued_by: "next" }, next])).toEqual(["old"]);
  // It took over already, and the total misses its latest balance.
  expect(
    ids([{ ...old, continued_by: "next" }, next], new Set(["next"])),
  ).toEqual(["next"]);
  expect(
    ids([
      { ...old, continued_by: "next" },
      { ...next, balance: checking.balance },
    ]),
  ).toEqual(["next"]);
});
