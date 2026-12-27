import type { components } from "@finance/api-client";
import type { TransferSaveStatus } from "../transactions/transactions.types";
import {
  renderToStaticMarkup as render,
  renderToReadableStream,
} from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import OverviewLayout from "../../(shell)/overview/layout";
import Overview from "../../(shell)/overview/page";
import { Accounts, Totals, type Account } from "./accounts";
import { Balances } from "./balances";
import { CashFlow } from "./cash-flow";
import { exactMoney, money } from "./format";
import {
  syntheticTransactions,
  syntheticTransactionAccounts,
} from "../transactions/transactions.fixtures";
import { Latest } from "./latest";
import type { TransferAnswers } from "./transfers";
import { Spending } from "./spending";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

type CategorySpending = components["schemas"]["CategorySpending"];

const accounts: Account[] = [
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
const [savings] = accounts;
const balance = savings.balance!;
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
it("dates a partial subtotal even when the trend has a gap", () => {
  const html = render(<Balances report={balances} accounts={accounts} />);
  const [headline, details] = html.split("</details>")[0].split("<details");
  expect(headline).toMatch(
    /Net worth.*\$1,300<span[^>]*>\.00<\/span>.*<strong>\+\$300\.00 \(\+30\.00%\)<\/strong> since Nov 30, 2025.*As of .*Dec 31, 2025.*Stale/,
  );
  expect(details).toContain("Partial: 1 of 2 accounts included</summary>");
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
    /Unavailable.*<strong>Change unavailable<\/strong> since Nov 30, 2025.*Partial: 0 of 1 accounts included/,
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
it("shows a single empty state without report content", async () => {
  const coverage = { included: 0, total: 0, unavailable: [], unsupported: [] };
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(
      request.url.endsWith("/accounts")
        ? []
        : request.url.includes("/transactions")
          ? { items: [], next_cursor: null, limit: 6, unsaved: [] }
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
    /Unavailable|<table|href=|One balance|Check this pair|posted yet|\$\d/,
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
      /1 account is left out.*href="\/accounts"[^>]*>Answer the question/,
    );
    if (html.includes("<details"))
      expect(html).toMatch(
        /Partial: 2 of 2 accounts included, possible copies left out/,
      );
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
    /Transfers to review.*<summary[^>]*>Partial: 1 of 2 accounts included<\/summary>.*Check this pair.*<\/details>/,
  );
  const range = "/transactions?start=2025-12-01&amp;end=2026-01-01";
  for (const category of ["uncategorized", "dining"])
    expect(html).toContain(range + "&amp;category=" + category);
  expect(html).toContain(range + '"');
  expect(html).toContain("-$10.00");
  expect(html).toContain("Uncategorized");
  expect(html).not.toContain('data-part="dining"');
  expect(html).toContain("Dec 2, 2025");
  expect(html).toContain("Synthetic savings");
  expect(html).toContain("1 one-sided transfer left out");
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
      <Spending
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
    <Spending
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
  expect(html).toContain("Transfers to review");
  expect(html).toContain("1 one-sided transfer left out");
});

const unanswered = {
  answered: {},
  changed: undefined,
  answer: async () => {},
  answerElsewhere: async () => ({ ok: false, error: "" }) as const,
  onShow: () => {},
} satisfies TransferAnswers;

it("asks about a pair only where the answer can be saved", () => {
  const demo = render(<Spending report={flow} accounts={accounts} />);
  expect(demo).toContain("Transfers to review");
  expect(demo).not.toMatch(/Same money, moved|Not a transfer|Take back/);
  const own = render(
    <Spending report={flow} accounts={accounts} answers={unanswered} />,
  );
  expect(own).toMatch(
    /role="group" aria-label="From Dec 1, 2025 · Synthetic savings · -\$50\.00\. To Dec 2, 2025/,
  );
  expect(own).toMatch(/aria-pressed="false"[^>]*>Same money, moved</);
  expect(own).toMatch(/aria-pressed="false"[^>]*>Not a transfer</);
  expect(own).not.toContain("Take back");
});

it("keeps an answered pair where it was, with its answer", () => {
  const [pair] = flow.transfers_to_review;
  const later = {
    ...pair,
    outflow: { ...pair.outflow, id: "8", posted_on: "2025-12-05" },
  };
  const input = { outflowId: "1", inflowId: "2", accepted: true };
  const save = { status: "saved", ...input } as const;
  const before = { ...flow, transfers_to_review: [pair, later] };
  const after = {
    ...flow,
    transfers_to_review: [later],
    matched_transfers: [{ ...pair, accepted: true }],
  };
  const now = { state: "matched", accepted: true, report: before } as const;
  const show = (report: typeof before, entry: TransferAnswers["answered"]) =>
    render(
      <Spending
        report={report}
        accounts={accounts}
        answers={{ ...unanswered, answered: entry }}
      />,
    );
  // The old figures are on screen first, and then the ones without this pair.
  for (const report of [before, after]) {
    const html = show(report, { "1/2": { pair, save, now } });
    expect(html.match(/role="group"/g)).toHaveLength(2);
    expect(html).toMatch(
      /From Dec 1, 2025.*You said this is the same money, moved.*aria-pressed="true"[^>]*>Same money, moved.*Take back.*role="status"[^>]*>Answer saved\..*From Dec 5, 2025/,
    );
  }
  // A newer report is right, also about an answer whose response was lost.
  const lost = {
    status: "failed",
    ...input,
    error: "Not confirmed.",
    unconfirmed: true,
  } as const;
  expect(show(after, { "1/2": { pair, save: lost } })).toMatch(
    /You said this is the same money, moved.*aria-pressed="true".*Answer saved\./,
  );
  expect(show(before, { "1/2": { pair, save: lost } })).toMatch(
    /Until you answer.*role="alert".*Not confirmed\./,
  );
  // A pair that was replaced is gone. Its answer was not taken back.
  const refused = {
    status: "failed",
    ...input,
    accepted: null,
    error: "Replaced.",
  } as const;
  const gone = show(
    { ...flow, transfers_to_review: [later] },
    { "1/2": { pair, save: refused } },
  );
  expect(gone).toMatch(/role="alert".*Replaced\./);
  expect(gone).not.toContain("Answer taken back.");
  const again = { ...before, as_of: "2026-01-02T00:00:00Z" };
  expect(show(again, { "1/2": { pair, save, now } })).not.toMatch(
    /You said|not treated as a transfer/,
  );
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
    expect(html).toContain("View monthly cash flow as a table");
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
  expect(links).toEqual(Array(4).fill("/transactions"));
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

it("shows an answered pair only in a period that it touches", () => {
  const row = {
    ...flow.excluded[0],
    posted_on: "2025-12-31",
  };
  const pair = { outflow: row, inflow: row, accepted: null };
  const show = (period: string, save?: TransferSaveStatus, during?: string) =>
    render(
      <Spending
        report={{
          ...flow,
          months: [{ ...flow.months[0], period }],
          transfers_to_review: [],
        }}
        accounts={accounts}
        answers={{ ...unanswered, answered: { "1/2": { pair, save, during } } }}
      />,
    );
  expect(show("2025-12")).toContain("Transfers to review");
  expect(show("2025-10")).not.toContain("Transfers to review");
  const answer = { outflowId: "1", inflowId: "2", accepted: true };
  expect(show("2025-10", { status: "saved", ...answer })).not.toContain(
    "Transfers to review",
  );
  // Saved again from there, it keeps its place and the focus.
  const during = "2025-10-01,2025-10-31";
  expect(show("2025-10", { status: "saved", ...answer }, during)).toContain(
    "Answer saved.",
  );
  // An answer that was not saved must not go without a word.
  const error = "Synthetic failure";
  const failed = show("2025-10", { status: "failed", ...answer, error });
  expect(failed).toContain(error);
  expect(failed).toContain("Until you answer");
});

it("lists active accounts with what is owed or unknown", () => {
  const html = render(
    <Accounts
      accounts={[
        ...accounts,
        {
          ...savings,
          id: "b",
          name: "Rewards",
          kind: "credit_card",
          balance: { ...balance, as_of: "2025-12-30", amount: "642.18" },
        },
        {
          ...savings,
          id: "c",
          name: "Lost",
          balance: { ...balance, as_of: "2025-12-29", amount: null },
        },
        { ...savings, id: "d", name: "New", balance: null },
        { ...savings, id: "e", name: "Retired", archived_at: common.as_of },
      ]}
    >
      <Totals
        accounts={accounts}
        report={{
          ...balances,
          assets: null,
          warnings: [
            {
              code: "possible_copies",
              message: "1 account may be a copy.",
              account_ids: ["b"],
              transaction_ids: [],
            },
            {
              code: "unknown_periods",
              message: "Unknown in 1 period.",
              account_ids: [],
              transaction_ids: [],
            },
          ],
        }}
      />
    </Accounts>,
  );
  expect(html).toMatch(/Synthetic savings.*Savings.*Dec 31, 2025.*\$0\.00/);
  expect(html).toMatch(/Rewards.*Credit card.*\$642\.18 owed/);
  expect(html).toMatch(/Lost.*Unknown on .*Dec 29, 2025.*Unavailable/);
  expect(html).not.toContain("Retired");
  expect(html).not.toContain("Unknown in 1 period.");
  expect(html).toMatch(
    /1 account may be a copy\..*assets<\/dt>.*Unavailable.*debts<\/dt>.*\$200\.00.*Partial: 1 of 2 accounts included, possible copies left out/,
  );
  expect(html).not.toContain("-$");
});

it("shows both sides once in Latest", () => {
  const html = render(
    <Latest
      accounts={syntheticTransactionAccounts}
      page={{
        items: syntheticTransactions.slice(9, 11),
        nextCursor: null,
        coverageGaps: [],
      }}
    />,
  );
  expect(html).toContain("Pinecrest Household Checking to Harbor Rewards Card");
  expect(html).toContain("Moved </span>$75.00");
  expect(html).not.toContain("Payment received");
});

it("lists the newest transactions and why some are not counted", () => {
  const item = {
    id: "1",
    accountId: "a",
    date: "2025-12-27",
    merchant: "Cafe",
    providerCategory: "dining",
    categoryOverride: null,
    ruleCategory: null,
    amount: "-31.75",
    currency: "USD",
    status: "posted" as const,
    exclusion: null,
  };
  const page = { nextCursor: null, coverageGaps: [] };
  const html = render(
    <Latest
      page={{
        ...page,
        coverageGaps: [{ accountId: "a", count: 2 }],
        items: [
          item,
          {
            ...item,
            id: "2",
            merchant: null,
            providerCategory: null,
            exclusion: {
              kind: "left_out_by_owner",
              counterpartAccountId: null,
            },
          },
          ...(
            [
              ["Transit", "unsupported_currency"],
              ["Savings", "internal_transfer"],
              ["Rewards", "card_payment"],
              ["Check", "uncategorized"],
            ] as const
          ).map(([merchant, kind]) => ({
            ...item,
            id: kind,
            merchant,
            exclusion: { kind, counterpartAccountId: null },
          })),
        ],
      }}
    />,
  );
  expect(html).toMatch(/Cafe.*Dec 27, 2025.*Dining.*-\$31\.75/);
  expect(html).toMatch(
    /Unknown merchant.*Uncategorized.*Not in spending, your choice/,
  );
  expect(html).toMatch(/Transit.*Other currency/);
  expect(html).toMatch(/Savings.*Own transfer/);
  expect(html).toMatch(/Rewards.*Card payment/);
  expect(html).toMatch(/Check.*No category/);
  expect(html).toContain("Some may be missing: 2");
  expect(render(<Latest page={{ ...page, items: [] }} />)).toContain(
    "No transactions have posted yet.",
  );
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
  // One-sided transfers and choices of the owner are money that left all the same.
  expect(uncounted).toMatch(/No spending is counted.*one-sided transfer/);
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
  ["/v1/demo/overview", ["Net worth", "Assets and debts"], "$1,300<"],
  ["/v1/demo/cash-flow", ["Spending", "Cash flow"], "$105<"],
  ["/v1/demo/accounts", ["Accounts"], "Savings"],
  ["/v1/demo/transactions", ["Latest"], "Cafe"],
])("keeps the other tiles when %s fails", async (failed, names, absent) => {
  const answers: Record<string, unknown> = {
    "/v1/demo/overview": balances,
    "/v1/demo/cash-flow": flow,
    "/v1/demo/accounts": accounts,
    "/v1/demo/transactions": {
      items: [{ ...row, merchant: "Cafe", status: "posted" }],
      next_cursor: null,
      limit: 6,
      unsaved: [],
    },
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
  for (const shown of ["$1,300<", "$105<", "Savings", "Cafe"])
    expect(html.includes(shown), shown).toBe(shown !== absent);
  expect(timeout.mock.calls).toEqual(Array(4).fill([10000]));
  expect(
    fetch.mock.calls
      .map(([request]) => {
        expect(request.cache).toBe("no-store");
        expect(request.headers.has("authorization")).toBe(false);
        const url = new URL(request.url);
        return url.pathname + url.search;
      })
      .sort(),
  ).toEqual([
    "/v1/demo/accounts",
    "/v1/demo/cash-flow",
    "/v1/demo/overview",
    "/v1/demo/transactions?status=posted&limit=6",
  ]);
});
