import type { components } from "@finance/api-client";
import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  MonthCategories,
  PendingSpending,
  SpendingScene,
} from "./monthly-spending";
import { loadLatestMonth, loadSpending } from "./source";

type CashFlow = components["schemas"]["CashFlow"];

const accounts = [{ id: "a", name: "Synthetic savings" }];
const none = { income: null, spending: null, net: null };
const report: CashFlow = {
  currency: "USD",
  as_of: "2026-02-01T13:25:00Z",
  coverage: { included: 2, total: 2, unavailable: [], unsupported: [] },
  warnings: [],
  total: { income: "300", spending: "30.75", net: "269.25" },
  months: [
    { period: "2025-10", ...none, partial: true },
    {
      period: "2025-11",
      income: "100",
      spending: "10.25",
      net: "89.75",
      partial: false,
    },
    {
      period: "2025-12",
      income: "200",
      spending: "20.50",
      net: "179.50",
      partial: false,
    },
  ],
  categories: [
    { category: "dining", amount: "5" },
    { category: "housing", amount: "15.50" },
  ],
  excluded: [],
  matched_transfers: [],
  separate_transfers: [],
  transfers_to_review: [],
  cards_to_review: 0,
};
const december = { ...report, months: report.months.slice(-1) };
const text = (html: string) => html.replace(/<[^>]+>/g, "");

describe("spending by month", () => {
  it("opens with the latest month, from every account", () => {
    const html = render(<SpendingScene report={report} accounts={accounts} />);
    expect(html).toMatch(/<h2[^>]*>Spent in Dec 2025<\/h2>/);
    expect(text(html)).toContain("$20.50$200.00 came in");
    expect(html).toContain(
      ", all accounts. The search and filters below do not change it.",
    );
    expect(html).toContain("2 of 2 accounts included");
    expect(html).toContain("View monthly cash flow as a table");
  });

  it("leaves an unknown month as a gap", () => {
    const html = render(<SpendingScene report={report} />);
    expect(html.match(/>No data<\/span>/g)).toHaveLength(1);
    expect(html).not.toMatch(/data-part="selected"/);
  });

  it("says when the month is not over or not complete", () => {
    const partial = {
      ...report,
      as_of: "2025-12-27T09:00:00Z",
      coverage: { ...report.coverage, included: 1 },
      months: report.months.map((month) => ({ ...month, partial: true })),
    };
    const html = render(<SpendingScene report={partial} />);
    expect(text(html)).toMatch(/Spent in Dec 2025 so far\$20/);
    expect(html).toContain("Partial: 1 of 2 accounts included");
    const went = render(
      <MonthCategories
        report={{ ...partial, months: partial.months.slice(-1) }}
        accounts={accounts}
      />,
    );
    expect(went).toContain("Where December 2025 went so far</h2>");
  });

  it("says that a finished month is partial", () => {
    const months = report.months.map((month) => ({ ...month, partial: true }));
    const html = render(<SpendingScene report={{ ...report, months }} />);
    expect(text(html)).toContain("Spent in Dec 2025 (partial)$20");
  });

  it("keeps what is left out in sight, in any of the months", () => {
    const warning = {
      code: "left_out_by_owner" as const,
      message: "You left 1 transaction out of income and spending.",
      account_ids: [],
      transaction_ids: ["t"],
    };
    const html = render(
      <SpendingScene report={{ ...report, warnings: [warning] }} />,
    );
    expect(html.split("<details")[0]).toContain(warning.message);
  });

  it("never shows an unknown month as zero", () => {
    const unknown = {
      ...report,
      // The API calls an unknown month partial as well.
      months: report.months.map((month) => ({
        ...month,
        ...none,
        partial: true,
      })),
    };
    const html = render(<SpendingScene report={unknown} />);
    expect(text(html)).toMatch(
      /Spent in Dec 2025UnavailableWhat came in is unavailable/,
    );
    expect(html).toContain("No spending is known for these months yet.");
    expect(html).not.toContain("$0");
    expect(html).not.toContain('role="slider"');
  });
});

describe("where a month went", () => {
  it("names the month and lists its categories, the largest first", () => {
    const html = render(
      <MonthCategories report={december} accounts={accounts} />,
    );
    expect(html).toMatch(/<h2[^>]*>Where December 2025 went<\/h2>/);
    expect(text(html)).toMatch(/Housing\$15\.50.*Dining\$5\.00/);
    expect(html).toContain(
      'href="/transactions?start=2025-12-01&amp;end=2026-01-01&amp;category=housing',
    );
  });

  it("puts no filter in an address where people sign in", () => {
    const html = render(
      <MonthCategories report={december} accounts={accounts} signedIn />,
    );
    expect(html).toContain("Housing");
    expect(html).not.toContain("href=");
  });

  it("tells an unknown month from one without spending", () => {
    const show = (spending: string | null) =>
      render(
        <MonthCategories
          report={{
            ...december,
            total: { ...december.total, spending },
            categories: [],
          }}
          accounts={accounts}
        />,
      );
    expect(show(null)).toContain("No spending is known for December 2025.");
    expect(show("0")).toContain("No spending is counted in December 2025.");
  });
});

it("announces loading only where it waits", () => {
  expect(render(<PendingSpending />)).not.toContain('role="status"');
  expect(render(<PendingSpending announce />)).toContain('role="status"');
});

describe("loading", () => {
  it("asks for the latest month once the months are known", async () => {
    const loadMonth = vi.fn(async () => december);
    const { flow, month } = loadSpending({
      loadCashFlow: async () => report,
      loadMonth,
    });
    expect(await flow).toBe(report);
    expect(await month).toBe(december);
    expect(loadMonth.mock.calls).toEqual([["2025-12"]]);
  });

  it("reads a promise from the server, whose then() returns nothing", async () => {
    const flow = {
      then: (resolve: (value: CashFlow) => void) => resolve(report),
    } as unknown as Promise<CashFlow>;
    const source = {
      loadCashFlow: async () => report,
      loadMonth: async () => december,
    };
    expect(await loadLatestMonth(source, flow)).toBe(december);
  });

  it("fails both when the months fail, without asking for one", async () => {
    const loadMonth = vi.fn(async () => december);
    const { flow, month } = loadSpending({
      loadCashFlow: () => Promise.reject(new Error("offline")),
      loadMonth,
    });
    expect(await Promise.all([flow, month])).toEqual([null, null]);
    expect(loadMonth).not.toHaveBeenCalled();
  });
});
