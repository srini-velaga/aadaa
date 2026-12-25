import type { components } from "@finance/api-client";
import {
  renderToStaticMarkup as render,
  renderToReadableStream,
} from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import OverviewLayout from "../../(shell)/overview/layout";
import Overview from "../../(shell)/overview/page";
import { Balances, CashFlow } from "./overview";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const accounts = [{ id: "a", name: "Synthetic savings" }];
const common = {
  currency: "USD" as const,
  as_of: "2026-02-01T13:25:00Z",
  coverage: { included: 1, total: 2, unavailable: ["a"], unsupported: [] },
  warnings: [
    {
      code: "missing_balances" as const,
      message: "One balance is missing.",
      account_ids: ["a"],
      transaction_ids: [],
    },
  ],
};
const unknownChange = { amount: null, percent: null };
const point = { change: unknownChange, change_to_end: unknownChange };
const balances: components["schemas"]["Overview"] = {
  ...common,
  day: "2025-12-31",
  oldest_balance: "2025-12-29",
  net_worth: "1300",
  assets: "1500",
  debts: "200",
  change: {
    since: "2025-11-30",
    baseline: "1000",
    amount: "300",
    percent: "30.00",
  },
  interval: "month",
  history: [
    {
      ...point,
      period: "2025-12",
      day: "2025-12-31",
      amount: null,
      partial: true,
    },
  ],
};
it("dates a partial subtotal even when the trend has a gap", () => {
  const html = render(<Balances report={balances} accounts={accounts} />);
  const [headline, details] = html.split("</details>")[0].split("<details");
  expect(headline).toMatch(
    /Net worth.*\$1,300<span[^>]*>\.00<\/span>.*<strong>\+\$300\.00 \(\+30\.00%\)<\/strong> <span[^>]*>since Nov 30, 2025.*As of .*Dec 31, 2025.*Stale/,
  );
  expect(details).toContain("Partial: 1 of 2 accounts included</summary>");
  expect(details).toContain("Oldest included balance Dec 29, 2025");
  expect(details).toContain("1:25 PM UTC");
  expect(details).toContain("One balance is missing.");
  expect(details).toContain("Accounts: Synthetic savings");
  expect(html).toContain("$200.00");
  expect(html).not.toContain("-$200");
  expect(html).not.toContain("href=");
});

it.each([balances.day, "2025-12-29"])(
  "keeps complete coverage neutral for %s",
  (oldest_balance) => {
    const report = {
      ...balances,
      oldest_balance,
      warnings: [],
      coverage: { ...common.coverage, included: 2, unavailable: [] },
    };
    const html = render(<Balances report={report} accounts={accounts} />);
    expect(html).toMatch(
      /<summary[^>]*>2 of 2 accounts included<\/summary>.*1:25 PM UTC/,
    );
    expect(html).not.toContain("Partial");
    expect(html.split("<details")[0].includes("Stale")).toBe(
      oldest_balance < balances.day,
    );
  },
);

it("never calls totals complete while transactions could not be saved", () => {
  const complete = {
    coverage: { ...common.coverage, included: 2, unavailable: [] },
    warnings: [
      {
        ...common.warnings[0],
        code: "unsaved_transactions" as const,
        message: "2 bank transactions could not be saved.",
      },
    ],
  };
  for (const html of [
    render(
      <Balances report={{ ...balances, ...complete }} accounts={accounts} />,
    ),
    render(<CashFlow report={{ ...flow, ...complete }} accounts={accounts} />),
  ])
    expect(html).toMatch(
      /Partial: 2 of 2 accounts included, some transactions missing<\/summary>.*2 bank transactions could not be saved\..*Accounts: Synthetic savings/,
    );
});

it("explains unsupported currencies inside coverage", () => {
  const report = {
    ...balances,
    coverage: { ...common.coverage, unavailable: [], unsupported: ["a"] },
    warnings: [
      {
        ...common.warnings[0],
        code: "unsupported_currency" as const,
        message: "Currency not supported.",
      },
    ],
  };
  expect(render(<Balances report={report} accounts={accounts} />)).toMatch(
    /Partial: 1 of 2 accounts included.*Currency not supported.*Accounts: Synthetic savings.*<\/details>/,
  );
});

it.each([
  ["9007199254740993.25", "30.00", "+$9,007,199,254,740,993.25 (+30.00%)"],
  ["-300", "-30.00", "-$300.00 (-30.00%)"],
  ["0.00", "0.00", "$0.00 (0.00%)"],
  ["-0.00", "-0.00", "$0.00 (0.00%)"],
])("shows the direction of %s exactly", (amount, percent, expected) => {
  const change = { ...balances.change, amount, percent };
  expect(
    render(<Balances report={{ ...balances, change }} accounts={accounts} />),
  ).toContain(expected);
});

it("keeps missing balances and change unavailable", () => {
  const html = render(
    <Balances
      accounts={null}
      report={{
        ...balances,
        coverage: {
          included: 0,
          total: 1,
          unavailable: ["a"],
          unsupported: [],
        },
        oldest_balance: null,
        net_worth: null,
        assets: null,
        debts: null,
        change: { ...balances.change, amount: null, percent: null },
      }}
    />,
  );
  expect(html).toMatch(
    /Unavailable.*<strong>Change unavailable<\/strong> <span[^>]*>since Nov 30, 2025.*Partial: 0 of 1 accounts included/,
  );
  expect(html).toContain("One balance is missing.");
  expect(html).not.toContain("Stale");
  expect(html).not.toMatch(/\$\d/);
});

it("does not age the sample against the read time or invent a percentage", () => {
  const html = render(
    <Balances
      accounts={accounts}
      report={{
        ...balances,
        oldest_balance: balances.day,
        change: { ...balances.change, percent: null },
      }}
    />,
  );
  expect(html).not.toContain("Stale");
  expect(html).not.toContain("null%");
  expect(html).toContain("$300.00");
});
const row = {
  id: "1",
  account_id: "a",
  posted_on: "2025-12-01",
  merchant: null,
  amount: "-50",
  currency: "USD",
};
const flow: components["schemas"]["CashFlow"] = {
  ...common,
  warnings: [
    {
      code: "transfers_to_review",
      message: "Check this pair.",
      account_ids: [],
      transaction_ids: ["1", "2"],
    },
  ],
  total: { income: "100", spending: "-5", net: "105" },
  months: [
    {
      period: "2025-12",
      income: "100",
      spending: "-5",
      net: "105",
      partial: true,
    },
  ],
  categories: [
    { category: null, amount: "5" },
    { category: "dining", amount: "-10" },
  ],
  excluded: [{ ...row, reason: "one_sided_transfer" }],
  matched_transfers: [],
  transfers_to_review: [
    {
      outflow: row,
      inflow: { ...row, id: "2", amount: "50", posted_on: "2025-12-02" },
    },
  ],
};
it("shows a single empty state without report content", async () => {
  const coverage = { included: 0, total: 0, unavailable: [], unsupported: [] };
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(
      request.url.endsWith("/accounts")
        ? []
        : {
            ...(request.url.endsWith("/overview") ? balances : flow),
            coverage,
          },
    ),
  );
  const stream = await renderToReadableStream(
    <OverviewLayout>
      <Overview />
    </OverviewLayout>,
  );
  await stream.allReady;
  const html = await new Response(stream).text();
  expect(html.match(/No accounts yet/g)).toHaveLength(1);
  expect(html).not.toMatch(
    /Unavailable|<article|<table|href=|One balance|Check this pair|\$\d/,
  );
});

it("shows the owner's own choices apart from the warnings", () => {
  const message = "You left 2 transactions out of income and spending.";
  const report = {
    ...flow,
    warnings: [
      ...flow.warnings,
      {
        code: "left_out_by_owner" as const,
        message,
        account_ids: [],
        transaction_ids: ["t1", "t2"],
      },
    ],
  };
  const html = render(<CashFlow report={report} accounts={accounts} />);
  expect(html.split(message)).toHaveLength(2);
  expect(html.split("<details")[0]).toContain(message);
  expect(render(<CashFlow report={flow} accounts={accounts} />)).not.toContain(
    "You left",
  );
});

it("asks about a possible copy outside the count", () => {
  const message = "1 account is left out because it may be a copy.";
  const warnings = [
    {
      code: "possible_copies" as const,
      message,
      account_ids: ["a"],
      transaction_ids: [],
    },
  ];
  const none = { ...balances.coverage, included: 0, total: 0 };
  const all = { ...balances.coverage, included: 2, total: 2 };
  for (const page of [
    <Balances
      key="1"
      report={{ ...balances, warnings, coverage: all }}
      accounts={null}
    />,
    // Also when no other account is left.
    <Balances
      key="2"
      report={{ ...balances, warnings, coverage: none }}
      accounts={null}
      signedIn
    />,
    <CashFlow
      key="3"
      report={{ ...flow, warnings, coverage: all }}
      accounts={null}
    />,
  ]) {
    const html = render(page);
    expect(html.split(message)).toHaveLength(2);
    expect(html.split("<details")[0]).toMatch(
      /1 account is left out.*href="\/accounts"[^>]*>Answer the question/,
    );
    if (html.includes("<details"))
      expect(html).toMatch(
        /Partial: 2 of 2 accounts included, possible copies left out/,
      );
  }
});

it("links the same signed categories as the chart and shows transfer details", () => {
  const html = render(<CashFlow report={flow} accounts={accounts} />);
  expect(html).toMatch(
    /<summary[^>]*>Partial: 1 of 2 accounts included<\/summary>.*Check this pair.*<\/details>.*Transfers to review/,
  );
  expect(html).toMatch(/<h3[^>]*>Transactions by category<\/h3>/);
  const range = "/transactions?start=2025-12-01&amp;end=2026-01-01";
  for (const category of ["income", "uncategorized", "dining"])
    expect(html).toContain(range + "&amp;category=" + category);
  expect(html).toContain(range + '"');
  expect(html.match(/-\$10\.00/g)).toHaveLength(2);
  expect(html).toContain("Uncategorized");
  expect(html).toContain("Check this pair.");
  expect(html).toContain("Dec 2, 2025");
  expect(html).toContain("Synthetic savings");
  expect(html).toContain("One-sided");
  expect(html).toContain("$105.00");
});

it("keeps the signed-in owner's filters out of every address", () => {
  const html = render(<CashFlow report={flow} accounts={accounts} signedIn />);
  const links = [...html.matchAll(/href="([^"]*)"/g)].map(([, href]) => href);
  expect(links).toEqual(["/transactions"]);
  expect(html).not.toMatch(/Spending opens|Transactions by category/);
  expect(html).toContain("$105.00");
});

it("says what is missing where nothing is known yet", () => {
  const unknown = { income: null, spending: null, net: null };
  const cashFlow = render(
    <CashFlow
      report={{
        ...flow,
        total: unknown,
        months: [{ period: "2025-12", partial: true, ...unknown }],
        categories: [],
      }}
      accounts={accounts}
      signedIn
    />,
  );
  expect(cashFlow).toContain("once an account has posted transactions in USD");
  expect(cashFlow).toContain("Unavailable");
  expect(cashFlow).not.toContain("<table");
  const netWorth = render(
    <Balances
      report={{
        ...balances,
        net_worth: null,
        change: { ...balances.change, ...unknownChange },
      }}
      accounts={accounts}
    />,
  );
  expect(netWorth).toContain(">Unavailable</span>");
  expect(netWorth).toContain("No net worth is known for this period yet.");
  expect(netWorth).not.toMatch(/<table|role="slider"|The hills start/);
});

it("does not call net worth unknown because its trend has only gaps", () => {
  const html = render(<Balances report={balances} accounts={accounts} />);
  expect(html).toContain("$1,300<");
  expect(html).not.toContain("No net worth is known");
});

it("keeps the past of a signed-in owner whose accounts are all archived", () => {
  const html = render(
    <Balances
      report={{
        ...balances,
        net_worth: null,
        coverage: { included: 0, total: 0, unavailable: [], unsupported: [] },
        history: [
          {
            ...point,
            period: "2025-11",
            day: "2025-11-30",
            amount: "900",
            partial: false,
          },
          {
            ...point,
            period: "2025-12",
            day: "2025-12-31",
            amount: null,
            partial: true,
          },
        ],
      }}
      accounts={accounts}
      signedIn
    />,
  );
  expect(html).toContain("No active accounts");
  expect(html).not.toContain("Start with an account");
  expect(html).toContain("View net worth as a table");
  expect(html).toContain("$900.00");
});

it("gives a signed-in owner without accounts a first step", () => {
  const html = render(
    <Balances
      report={{
        ...balances,
        net_worth: null,
        coverage: { included: 0, total: 0, unavailable: [], unsupported: [] },
      }}
      accounts={[]}
      signedIn
    />,
  );
  expect(html).toContain("Start with an account");
  expect(html).toContain('href="/accounts"');
  expect(html).not.toMatch(/\$\d|Unavailable|sample/i);
});

it.each([
  ["/v1/demo/overview", "Net worth", "$105.00", "$1,300<"],
  ["/v1/demo/cash-flow", "Cash flow", "$1,300<", "$105.00"],
])(
  "keeps the other report when %s fails",
  async (failed, name, visible, absent) => {
    const timeout = vi.spyOn(AbortSignal, "timeout");
    const fetch = vi.fn(async (request: Request) => {
      const path = new URL(request.url).pathname;
      if (path === failed) return new Response(null, { status: 503 });
      return Response.json(
        path === "/v1/demo/accounts"
          ? accounts
          : path === "/v1/demo/overview"
            ? balances
            : flow,
      );
    });
    vi.stubGlobal("fetch", fetch);
    const stream = await renderToReadableStream(
      <OverviewLayout>
        <Overview />
      </OverviewLayout>,
    );
    await stream.allReady;
    const html = await new Response(stream).text();
    expect(html).toContain("Try again: " + name);
    if (name === "Net worth") {
      expect(html).not.toMatch(/Loading net worth|>Net worth<\/h2>/);
    }
    expect(html).toContain(visible);
    expect(html).not.toContain(absent);
    expect(timeout.mock.calls).toEqual([[10000], [10000], [10000]]);
    expect(
      fetch.mock.calls
        .map(([request]) => {
          expect(request.cache).toBe("no-store");
          expect(request.headers.has("authorization")).toBe(false);
          const url = new URL(request.url);
          return url.pathname + url.search;
        })
        .sort(),
    ).toEqual(["/v1/demo/accounts", "/v1/demo/cash-flow", "/v1/demo/overview"]);
  },
);
