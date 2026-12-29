import type { components } from "@finance/api-client";
import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SpendingScene } from "./monthly-spending";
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
const text = (html: string) => html.replace(/<[^>]+>/g, "");

describe("spending by month", () => {
  it("opens with the latest month, from every account", () => {
    const html = render(<SpendingScene report={report} accounts={accounts} />);
    expect(html).toMatch(/<h2[^>]*>Spent in Dec 2025<\/h2>/);
    expect(text(html)).toContain("$20.50$200.00 came in");
    expect(html).toContain(", all accounts.");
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

it("only announces loading from the page", () => {
  expect(render(<SpendingScene announce={false} />)).not.toContain(
    'role="status"',
  );
  expect(render(<SpendingScene />)).toContain('role="status"');
});
