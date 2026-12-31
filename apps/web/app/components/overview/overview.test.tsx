import type { components } from "@finance/api-client";
import { OneSided, ReviewLink } from "./transfers";
import {
  renderToStaticMarkup as render,
  renderToReadableStream,
} from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import OverviewLayout from "../../(shell)/overview/layout";
import Overview from "../../(shell)/overview/page";
import { Balances } from "./balances";
import { CashFlow } from "./cash-flow";
import { exactMoney, money } from "./format";

import { Spending } from "./spending";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

type CategorySpending = components["schemas"]["CategorySpending"];

const accounts: components["schemas"]["DemoAccount"][] = [
  {
    id: "a",
    name: "Synthetic savings",
    kind: "savings",
    archived_at: null,
    balance: {
      as_of: "2025-12-31",
      amount: "0.00",
      currency: "USD",
      note: null,
      observed_at: "2025-12-31T09:00:00Z",
    },
    currency: "USD",
    institution_name: null,
    source: "synthetic",
  },
];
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
  estimated_history: null,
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
it("names a partial total, its date and what is missing", () => {
  const html = render(<Balances report={balances} accounts={accounts} />);
  const [headline, details] = html.split("</details>")[0].split("<details");
  expect(headline).toMatch(
    /Known balance.*\$1,300<span[^>]*>\.00<\/span>.*As of .*Dec 31, 2025.*1 of 2 accounts included.*Oldest balance from Dec 29/,
  );
  // One month says nothing about a year.
  expect(headline).not.toMatch(/Net worth|since Nov 30|Stale/);
  expect(details).toContain("Synthetic savings unavailable</summary>");
  expect(details).toContain("This is only what is known.");
  expect(details).toContain("Oldest included balance Dec 29, 2025");
  expect(details).toContain("1:25 PM UTC");
  expect(details).toContain("One balance is missing.");
  expect(details).toContain("Accounts: Synthetic savings");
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
    expect(html).toMatch(/Net worth.*2 accounts.*About this total<\/summary>/);
    expect(html).toContain("1:25 PM UTC");
    expect(html).not.toMatch(/Partial|Known/);
    expect(html.split("<details")[0].includes("Oldest balance")).toBe(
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
  expect(
    render(
      <Balances report={{ ...balances, ...complete }} accounts={accounts} />,
    ),
  ).toMatch(
    /2 accounts.*Some transactions missing.*<summary.*2 bank transactions could not be saved\..*Accounts: Synthetic savings/,
  );
  for (const html of [
    render(<CashFlow report={{ ...flow, ...complete }} accounts={accounts} />),
    render(<Spending report={{ ...flow, ...complete }} accounts={accounts} />),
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
    /1 of 2 accounts included.*Synthetic savings is not in USD<\/summary>.*Currency not supported.*Accounts: Synthetic savings.*<\/details>/,
  );
});

it.each([
  ["9007199254740993.25", "30.00", "+$9,007,199,254,740,993.25 (+30.00%)"],
  ["-300", "-30.00", "-$300.00 (-30.00%)"],
  ["0.00", "0.00", "$0.00 (0.00%)"],
  ["-0.00", "-0.00", "$0.00 (0.00%)"],
])("shows the direction of %s exactly", (amount, percent, expected) => {
  const change = { ...balances.change, amount, percent };
  const history = ["10", "11", "12"].map((month) => ({
    ...point,
    period: "2025-" + month,
    day: `2025-${month}-28`,
    amount: "5",
    partial: false,
  }));
  expect(
    render(
      <Balances
        report={{ ...balances, change, history }}
        accounts={accounts}
      />,
    ),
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
    /Unavailable.*0 of 1 accounts included.*No USD balance is known yet/,
  );
  expect(html).toContain("One balance is missing.");
  expect(html).not.toMatch(/Oldest|since/);
  expect(html).not.toMatch(/\$\d/);
});

it("does not age the sample against the read time", () => {
  const report = { ...balances, oldest_balance: balances.day };
  const html = render(<Balances accounts={accounts} report={report} />);
  expect(html).not.toMatch(/Oldest balance|Updated today|null%/);
  expect(html).toMatch(/As of .*Dec 31, 2025/);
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
  cards_to_review: 0,
  categories: [
    { category: null, amount: "5" },
    { category: "dining", amount: "-10" },
  ],
  excluded: [{ ...row, id: "3", reason: "one_sided_transfer" }],
  matched_transfers: [],
  separate_transfers: [],
  transfers_to_review: [
    {
      outflow: row,
      inflow: { ...row, id: "2", amount: "50", posted_on: "2025-12-02" },
      accepted: null,
    },
  ],
};
it.each([
  [false, false],
  [true, false],
  [false, true],
])(
  "keeps only outstanding actions without active accounts (bank %s, archived %s)",
  async (bank, archived) => {
    const coverage = {
      included: 0,
      total: 0,
      unavailable: [],
      unsupported: [],
    };
    vi.stubGlobal("fetch", async (request: Request) =>
      Response.json(
        request.url.endsWith("/alerts")
          ? {
              alerts: bank
                ? [
                    {
                      kind: "bank_sign_in",
                      read: false,
                      id: "a",
                      institution_name: null,
                      connection_id: "synthetic",
                    },
                  ]
                : [],
            }
          : request.url.endsWith("/accounts")
            ? archived
              ? [{ id: "a", archived_at: "2025-11-30" }]
              : []
            : request.url.endsWith("/recurring-payments")
              ? { payments: [], upcoming: [] }
              : request.url.endsWith("/looking-ahead")
                ? { expected: null }
                : {
                    ...(request.url.endsWith("/overview") ? balances : flow),
                    months: [],
                    items: [],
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
    expect(html.includes("A bank needs a new sign-in")).toBe(bank);
    expect(html).not.toContain("Looking ahead");
    expect(html.includes('aria-label="Alerts"')).toBe(bank);
    expect(html.includes('href="/overview#accounts"')).toBe(bank);
    expect(html).not.toMatch(
      /Unavailable|<table|One balance|Check this pair|posted yet|\$\d/,
    );
  },
);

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
  const html = render(<Spending report={report} accounts={accounts} />);
  expect(html.split(message)).toHaveLength(2);
  expect(html.split("<details")[0]).toContain(message);
  expect(render(<Spending report={flow} accounts={accounts} />)).not.toContain(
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
      archived={null}
      signedIn
    />,
    <Spending
      key="3"
      report={{ ...flow, warnings, coverage: all }}
      accounts={null}
    />,
  ]) {
    const html = render(page);
    expect(html.split(message)).toHaveLength(2);
    expect(html.split("<details")[0]).toMatch(
      /1 account is left out.*href="\/overview#accounts"[^>]*>Answer the question/,
    );
    if (html.includes("<details"))
      expect(html).toMatch(/possible copies left out/i);
  }
});

it("names five categories and folds the others into one exact amount", () => {
  const categories = [
    ["housing", "17400.00"],
    [null, "50.00"],
    ["transport", "900.00"],
    ["groceries", "800.00"],
    ["utilities", "700.00"],
    ["dining", "0.10"],
    ["shopping", "-45.00"],
    ["health", "0.20"],
  ].map(([category, amount]) => ({ category, amount }) as CategorySpending);
  const html = render(
    <Spending
      report={{
        ...flow,
        total: { ...flow.total, spending: "19805.30" },
        categories,
      }}
      accounts={accounts}
    />,
  );
  expect(html).toMatch(/\$19,805<span[^>]*>\.30<\/span>/);
  const [figures] = html.split("<details");
  const entries = [...figures.matchAll(/<li>.*?<\/li>/g)].map(
    ([entry]) => entry,
  );
  expect(entries).toHaveLength(6);
  for (const [n, text] of [
    "Housing",
    "Transport",
    "Groceries",
    "Utilities",
    "Uncategorized",
  ].entries())
    expect(entries[n]).toContain(text);
  expect(entries[5]).toMatch(
    /<button[^>]*aria-expanded="false".*3 more.*-\$44\.70/,
  );
  // The folded part is a refund on balance, so the bar has no place for it.
  expect(html.match(/data-part="[^"]*"/g)).toEqual(
    ["housing", "transport", "groceries", "utilities", "uncategorized"].map(
      (part) => `data-part="${part}"`,
    ),
  );
  expect(html).not.toContain("%<");
});

it("links the signed categories and shows transfer details", () => {
  const html = render(<Spending report={flow} accounts={accounts} />);
  expect(html).toContain("Dec 1, 2025 to Dec 31, 2025");
  expect(html).toMatch(
    /href="\/transactions#review".*Needs review · (?:<!-- -->)?1.*<summary[^>]*>Partial: 1 of 2 accounts included<\/summary>.*Check this pair.*<\/details>/,
  );
  const range = "/transactions?start=2025-12-01&amp;end=2026-01-01";
  for (const category of ["uncategorized", "dining"])
    expect(html).toContain(range + "&amp;category=" + category);
  expect(html).toContain(range + '"');
  expect(html).toContain("-$10.00");
  expect(html).toContain("Uncategorized");
  expect(html).not.toContain('data-part="dining"');
  // The questions are answered on Transactions, and nothing else waits here.
  expect(html).not.toMatch(/Same money, moved|one-sided/);
});

it("shows totals in cents and single rows with every digit", () => {
  expect(money("-133256.2095")).toBe("-$133,256.21");
  expect(money("1.005", "JPY")).toBe("¥1");
  expect(money("0.0012")).toBe("$0.0012");
  expect(money(null)).toBe("Unavailable");
  expect(exactMoney("-133256.2095")).toBe("-$133,256.2095");
});

it("folds one-sided transfers into one line", () => {
  const some = (ids: string[]) =>
    render(
      <OneSided
        report={{
          ...flow,
          excluded: [
            ...ids.map((id) => ({
              ...row,
              id,
              reason: "one_sided_transfer" as const,
            })),
            { ...row, id: "pending", reason: "pending" },
          ],
        }}
        accounts={accounts}
      />,
    );
  const several = some(["a", "b", "c"]);
  expect(several).toMatch(/<summary[^>]*>3 one-sided transfers left out</);
  const [, list] = several.split("one-sided transfers left out");
  expect(list.split("</details>")[0].match(/<li/g)).toHaveLength(3);
  expect(some(["a"])).toMatch(/<summary[^>]*>1 one-sided transfer left out</);
  expect(some([])).not.toContain("one-sided");
});

it("asks about a transfer or counts it as one-sided, but not both", () => {
  const [{ outflow, inflow }] = flow.transfers_to_review;
  const html = render(
    <OneSided
      report={{
        ...flow,
        excluded: [outflow, inflow, { ...outflow, id: "alone" }].map((row) => ({
          ...row,
          reason: "one_sided_transfer" as const,
        })),
      }}
      accounts={accounts}
    />,
  );
  expect(html).toContain("1 one-sided transfer left out");
});

it("counts the cards that wait, also from an older API", () => {
  const link = (cards_to_review?: number) =>
    render(
      <ReviewLink
        report={{ ...flow, cards_to_review: cards_to_review as number }}
      />,
    );
  expect(link(2)).toMatch(/Needs review · (?:<!-- -->)?3/);
  expect(link(undefined)).toMatch(/Needs review · (?:<!-- -->)?1/);
  expect(
    render(
      <ReviewLink
        report={{ ...flow, transfers_to_review: [], cards_to_review: 0 }}
      />,
    ),
  ).toBe("");
});

it.each([
  ["100", "105.00", "$105", /kept from .*\$100\.00.* of income/],
  ["100", "0.00", "$0", /left from .*\$100\.00.* of income/],
  ["100", "-20.00", "-$20", /More was spent than the .*\$100\.00.* of income/],
  [null, null, "Unavailable", /Income .*Unavailable/],
])(
  "says in words what income %s and net %s mean",
  (income, net, big, words) => {
    const html = render(
      <CashFlow
        report={{ ...flow, total: { ...flow.total, income, net } }}
        accounts={accounts}
      />,
    );
    expect(html).toMatch(words);
    expect(html).toContain(">" + big + "<");
    expect(html).toContain("Dec 1, 2025 to Dec 31, 2025");
    expect(html).toContain("&amp;category=income");
    expect(html).toContain("View data");
  },
);

it("keeps the signed-in owner's filters out of every address", () => {
  const html = render(
    <>
      <Spending report={flow} accounts={accounts} onOpen={() => {}} />
      <CashFlow report={flow} accounts={accounts} onOpen={() => {}} />
    </>,
  );
  const links = [...html.matchAll(/href="([^"]*)"/g)].map(([, href]) => href);
  // All of them, both categories and the income.
  expect(links.filter((href) => href !== "/transactions#review")).toEqual(
    Array(4).fill("/transactions"),
  );
  expect(html).toContain("$100.00");
});

it("says that a month is not over, and compares it with no full one", () => {
  const november = { ...flow.months[0], period: "2025-11" };
  const report = {
    ...flow,
    as_of: "2025-12-09T13:25:00Z",
    months: [november, flow.months[0]],
  };
  const html = render(
    <>
      <Spending report={report} accounts={accounts} />
      <CashFlow report={report} accounts={accounts} />
    </>,
  );
  const dates = "Nov 1, 2025 to Dec 9, 2025. December is not over.";
  expect(html.split(dates)).toHaveLength(3);
  expect(html).toContain(
    "Dec 2025 is not over, so it does not compare with a full month.",
  );
  expect(html).toContain(">Dec 2025 so far</th>");
  // Links still take in the whole month, with what is dated later in it.
  expect(html).toContain("start=2025-11-01&amp;end=2026-01-01");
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
      onOpen={() => {}}
    />,
  );
  expect(cashFlow).toContain("once an account has posted transactions in USD");
  expect(cashFlow).toContain(">Unavailable</span>");
  expect(cashFlow).not.toContain("<table");
  const spending = render(
    <Spending
      report={{ ...flow, total: unknown, categories: [] }}
      accounts={accounts}
    />,
  );
  expect(spending).toContain(">Unavailable</span>");
  expect(spending).toContain("No spending is known for these months yet.");
  const uncounted = render(
    <Spending
      report={{
        ...flow,
        total: { ...flow.total, spending: "0" },
        categories: [],
      }}
      accounts={accounts}
    />,
  );
  // Choices of the owner can be money that left all the same, so it is not "unknown".
  expect(uncounted).toContain("No spending is counted in these months.");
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
  expect(netWorth).toContain("No USD balance is known yet.");
  expect(netWorth).not.toMatch(/<table|role="slider"|The hills start/);
});

it("does not call net worth unknown because its trend has only gaps", () => {
  const html = render(<Balances report={balances} accounts={accounts} />);
  expect(html).toContain("$1,300<");
  expect(html).not.toContain("No USD balance is known");
});

const nobody = {
  ...balances,
  net_worth: null,
  coverage: { included: 0, total: 0, unavailable: [], unsupported: [] },
};
const without = (archived?: boolean | null, signedIn = true) =>
  render(
    <Balances
      report={{
        ...nobody,
        history: [{ ...balances.history[0], amount: "900" }],
      }}
      accounts={accounts}
      archived={archived}
      signedIn={signedIn}
    />,
  );

it("offers to add or restore when every account is archived, without its past", () => {
  const html = without(true);
  expect(html).toContain("No active accounts");
  expect(html).toMatch(
    /<button.*Add account.*href="\/overview#accounts"[^>]*>Restore an account/,
  );
  expect(html).not.toMatch(/Start with an account|View data|\$900/);
});

it("gives a signed-in owner without accounts a first step", () => {
  const html = without(false);
  expect(html).toContain("Start with an account");
  expect(html).toContain("Add account");
  expect(html).not.toMatch(/\$\d|Unavailable|sample|Restore/i);
});

it("never takes a list that loads or fails for a first visit", () => {
  expect(without()).toContain("Loading net worth…");
  expect(without(null)).toContain("No active accounts");
  for (const archived of [undefined, null])
    expect(without(archived)).not.toMatch(/first account|Start with/);
});

it("changes nothing in the demo", () => {
  expect(without(false, false)).toContain("No accounts yet");
  expect(without(true, false)).toContain("Account details");
  for (const archived of [true, false])
    expect(without(archived, false)).not.toMatch(/<button|Restore/);
});

it.each([
  ["/v1/demo/overview", ["Net worth"], "$1,300<"],
  ["/v1/demo/cash-flow", ["This month"], ""],
  ["/v1/demo/transactions", ["Recent activity"], ""],
  ["/v1/demo/accounts", ["Accounts"], ""],
  ["/v1/demo/alerts", ["Alerts"], ""],
])("keeps the other tiles when %s fails", async (failed, names, absent) => {
  const answers: Record<string, unknown> = {
    "/v1/demo/overview": balances,
    "/v1/demo/cash-flow": flow,
    "/v1/demo/accounts": accounts,
    "/v1/demo/alerts": { alerts: [] },
    "/v1/demo/transactions": { items: [], next_cursor: null },
  };
  const timeout = vi.spyOn(AbortSignal, "timeout");
  const fetch = vi.fn(async (request: Request) => {
    const path = new URL(request.url).pathname;
    return path === failed
      ? new Response(null, { status: 503 })
      : Response.json(answers[path]);
  });
  vi.stubGlobal("fetch", fetch);
  const stream = await renderToReadableStream(
    <OverviewLayout>
      <Overview />
    </OverviewLayout>,
  );
  await stream.allReady;
  const html = await new Response(stream).text();
  expect(
    [...html.matchAll(/Try again: ([^<"]*)/g)].map(([, name]) => name).sort(),
  ).toEqual([...names].sort());
  expect(html.includes("$1,300<")).toBe(absent !== "$1,300<");
  expect(html).not.toMatch(
    /Likely costs|\$105<|data-tile="(Spending|Cash flow|Alerts)"/,
  );
  expect(html).toContain("Loading questions…");
  if (failed !== "/v1/demo/accounts") {
    expect(html).toContain('data-account="a"');
    expect(html).not.toContain("What you have");
  }
  // Two more tell whether what was kept in the month can be said.
  const checks =
    failed === "/v1/demo/cash-flow"
      ? []
      : ["/v1/demo/cash-flow/breakdown?interval=month", "/v1/demo/recaps"];
  expect(timeout.mock.calls).toEqual(Array(5 + checks.length).fill([10000]));
  expect(
    fetch.mock.calls
      .map(([request]) => {
        expect(request.cache).toBe("no-store");
        expect(request.headers.has("authorization")).toBe(false);
        const url = new URL(request.url);
        return url.pathname + url.search;
      })
      .sort(),
  ).toEqual(
    [
      ...checks,
      "/v1/demo/accounts",
      "/v1/demo/alerts",
      "/v1/demo/cash-flow",
      "/v1/demo/overview",
      "/v1/demo/transactions",
    ].sort(),
  );
});

it("keeps distinct coverage and older dates with their own values", () => {
  const html = render(
    <>
      <Balances report={balances} accounts={accounts} />
      <Spending
        report={{
          ...flow,
          coverage: { ...flow.coverage, total: 4, included: 3 },
        }}
        accounts={accounts}
      />
    </>,
  );
  expect(html).toMatch(
    /1 of 2 accounts included.*Oldest balance.*Spending.*Partial: 3 of 4 accounts included/,
  );
  expect(html.match(/Oldest balance/g)).toHaveLength(1);
});
