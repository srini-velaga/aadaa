import { AccountGroups } from "../overview/account-groups";
import type { components } from "@finance/api-client";
import { renderToReadableStream, renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import AccountsPage from "../../(shell)/accounts/page";
import { read } from "../../read";

vi.mock("../../read", () => ({ read: vi.fn() }));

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

async function render(
  accounts: Account[] | null,
  overview: typeof report | null = null,
) {
  // The page asks for its accounts first.
  vi.mocked(read)
    .mockResolvedValueOnce(accounts)
    .mockResolvedValueOnce(overview);
  const stream = await renderToReadableStream(<AccountsPage />);
  await stream.allReady;
  return (await new Response(stream).text()).replace(/<!--.*?-->/g, "");
}

it("shows loading while the accounts request is pending", () => {
  vi.mocked(read).mockReturnValueOnce(new Promise(() => {}));
  vi.mocked(read).mockResolvedValueOnce(report);
  const html = renderToStaticMarkup(<AccountsPage />);
  expect(html).toContain("Loading accounts…");
  expect(html).not.toMatch(/\$|Unavailable/);
});

it("keeps the balance and reserves one line only for an open credit card while rewards load", async () => {
  vi.mocked(read)
    .mockResolvedValueOnce([
      card,
      { ...card, id: "2", archived_at: "2026-01-03T12:00:00Z" },
      { ...card, id: "3", kind: "loan" },
    ])
    .mockResolvedValueOnce(report)
    .mockReturnValueOnce(new Promise(() => {}));
  const stream = await renderToReadableStream(<AccountsPage />);
  await stream.allReady;
  const html = await new Response(stream).text();
  // The stream can include both the fallback group and the one with totals.
  const groups =
    html.match(/<ul aria-label="Cards and loans".*?<\/ul>/gs) ?? [];
  expect(groups.length).toBeGreaterThan(0);
  for (const group of groups)
    expect(group.match(/aria-label="Loading rewards"/g)).toHaveLength(1);
  expect(html).toContain("$642.18 owed");
});

it("groups accounts, and keeps archived ones and rounds to cents without a float", async () => {
  const wallet: Account = {
    ...card,
    id: "2",
    name: "Wallet",
    kind: "cash",
    archived_at: "2026-01-03T12:00:00Z",
    balance: { ...card.balance!, amount: "-9007199254740993.125" },
  };
  const html = await render([card, wallet], report);
  expect(html).toMatch(
    /Wallet.*Cash · Archived · Not in the totals.*Cards and loans.*Rewards.*Credit card.*\$642.18 owed.*Jan 1, 2026/,
  );
  expect(html).toContain("-$9,007,199,254,740,993.13");
  expect(html).not.toMatch(/<button|<a /);
});

it.each([
  ["loan", "-5.20", "$5.20 credit in your favor"],
  ["credit_card", "0.00", "$0.00"],
  ["mortgage", "12", "$12.00 owed"],
  ["other_debt", "-0.00", "$0.00"],
] as const)("describes %s with %s", async (kind, amount, label) => {
  const html = await render([
    { ...card, kind, balance: { ...card.balance!, amount } },
  ]);
  expect(html).toContain(">" + label + "<");
});

it("distinguishes an unknown entry from no entry", async () => {
  const missing = await render([{ ...card, balance: null }]);
  expect(missing).toContain("Unavailable");
  expect(missing).not.toMatch(/<time|\$|owed/);
  const unknown = await render([
    { ...card, balance: { ...card.balance!, amount: null } },
  ]);
  expect(unknown).toMatch(/Unavailable.*Unknown on .*Jan 1, 2026/);
  expect(unknown).not.toMatch(/\$|owed|As of/);
});

it("separates empty and failed reads", async () => {
  expect(await render([])).toContain("No accounts");
  expect(await render(null)).toContain("Try again: Accounts");
  // The accounts stay without their totals.
  const html = await render([card]);
  expect(html).toContain("Try again: Totals");
  expect(html).toContain("$642.18 owed");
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

it("shows what the overview counts as fields, and debts on the same scale", async () => {
  const html = await render(all, totals);
  const words = text(html);
  expect(words).toContain(
    "What you have $22,071.70 in 2 accounts, with balances from Dec 31, 2025 to Jan 1, 2026",
  );
  expect(words).toContain("Investments 80.6% Cash 19.4%");
  expect(words).toContain("You owe $642.18 Rewards, drawn on the same scale");
  expect(html).toMatch(/data-part="debts"[^>]*style="width:2\.9\d+%"/);
  expect(words).toContain("Partial: 3 of 4 accounts included");
  expect(words).toContain("Cash $4,285.50 Main checking");
  expect(words).toContain("Savings · Not in the totals");
  expect(html).toContain('aria-valuetext="What you have: $22,071.70"');
});

it("cuts the bar off when more is owed than there is", async () => {
  const html = await render(
    [{ ...card, balance: { ...card.balance!, amount: "9000" } }, checking],
    {
      ...report,
      assets: "4285.50",
      debts: "9000",
      coverage: { ...report.coverage, included: 2, total: 2 },
    },
  );
  expect(html).toMatch(/data-part="debts"[^>]*style="width:100%"/);
  expect(text(html)).toContain(
    "You owe $9,000.00 Rewards. It is more than what you have, so the bar is cut off",
  );
});

it("draws no parts that do not add up to the total", async () => {
  const html = await render(all, { ...totals, assets: "1.00" });
  expect(html).not.toMatch(/role="slider"|data-part=/);
  expect(text(html)).toContain("What you have $1.00 The parts are left out");
  expect(text(html)).toContain("You owe $642.18");
});

it("never shows zero for totals that are not known", async () => {
  const html = await render([vacation], {
    ...totals,
    net_worth: null,
    assets: null,
    debts: null,
    coverage: { ...totals.coverage, included: 0, total: 1 },
  });
  expect(text(html)).toContain(
    "What you have Unavailable No USD balance is known yet for what you have",
  );
  expect(html).not.toMatch(/\$|You owe|role="slider"/);
});

it("does not call a known debt unknown when no asset is known", async () => {
  const html = await render([card, vacation], {
    ...totals,
    assets: null,
    coverage: { ...totals.coverage, included: 1, total: 2 },
  });
  expect(text(html)).toContain("No USD balance is known yet for what you have");
  // There is no scale to draw it on.
  expect(text(html)).toContain("You owe $642.18 Rewards Partial: 1 of 2");
  expect(html).not.toContain('data-part="debts"');
});

it("uses the report date once and keeps stale, missing and credit balances distinct on Overview", () => {
  const source = { loadHoldings: vi.fn(), loadHistory: vi.fn() };
  const credit = { ...card, balance: { ...card.balance!, amount: "-5.20" } };
  const html = renderToStaticMarkup(
    <AccountGroups
      accounts={[checking, vacation, brokerage, credit]}
      report={{ ...totals, day: "2026-01-01", debts: "-5.20" }}
      source={source}
    />,
  );
  expect(source.loadHoldings).not.toHaveBeenCalled();
  expect(source.loadHistory).not.toHaveBeenCalled();
  expect(html.match(/aria-expanded="false"/g)).toHaveLength(4);
  const words = text(html);
  expect(words).toContain(
    "Cash $4,285.50 Main checking $4,285.50 Vacation Not in net worth Unavailable",
  );
  expect(words).toContain(
    "Investments $17,786.20 Brokerage As of Dec 31, 2025 $17,786.20",
  );
  expect(words).toContain(
    "Cards and loans $5.20 credit in your favor Rewards $5.20 credit in your favor",
  );
  expect(words).not.toMatch(/Jan 1|22,071|What you have/);
});

it("keeps every account without a matching bank, including long names", () => {
  const rows = Array.from({ length: 80 }, (_, i) => ({
    ...checking,
    id: String(i),
    source: "plaid",
    name: "A".repeat(95) + i,
  }));
  const html = renderToStaticMarkup(
    <AccountGroups
      accounts={rows}
      report={null}
      source={{ loadHoldings: vi.fn() }}
    />,
  );
  expect(html.match(/<button/g)).toHaveLength(rows.length);
  expect(html).toContain(rows[79].name);
});

it("leaves foreign balances in their own currency outside the USD subtotal", () => {
  const euro = {
    ...checking,
    name: "Travel",
    id: "euro",
    currency: "EUR",
    balance: { ...checking.balance!, currency: "EUR", amount: "50" },
  };
  const html = renderToStaticMarkup(
    <AccountGroups
      accounts={[checking, euro]}
      report={{
        ...totals,
        assets: "4285.50",
        debts: "0",
        coverage: {
          included: 1,
          total: 2,
          unavailable: [],
          unsupported: ["euro"],
        },
      }}
      source={{ loadHoldings: vi.fn() }}
    />,
  );
  expect(text(html)).toContain("Cash $4,285.50");
  expect(text(html)).toContain("Travel Not in net worth · EUR");
  expect(html).toContain("€50.00");
});
