import LoadingRecurring from "./(shell)/overview/recurring/loading";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import OverviewLayout from "./(shell)/overview/layout";
import Overview from "./(shell)/overview/page";
import LoadingOverview from "./(shell)/overview/loading";
import LoadingAccounts from "./(shell)/accounts/loading";
import LoadingInvestments from "./(shell)/investments/loading";
import LoadingTransactions from "./(shell)/transactions/(list)/loading";
import pkg from "../package.json";

afterEach(() => {
  vi.unstubAllGlobals();
});

it.each([
  [
    () => (
      <OverviewLayout>
        <LoadingOverview />
      </OverviewLayout>
    ),
    "Overview",
    "net worth",
  ],
  [LoadingRecurring, "Recurring payments", "recurring payments"],
  [LoadingAccounts, "Accounts", "accounts"],
  [LoadingInvestments, "Investments", "investments"],
  [LoadingTransactions, "Transactions", "transactions"],
] as const)(
  "leaves loading announcements to the page for %s",
  (Placeholder, title, section) => {
    const html = renderToStaticMarkup(<Placeholder />);
    expect(html).toMatch(new RegExp(`<h1[^>]*>${title}</h1>`));
    expect(html).toContain(`Loading ${section}…`);
    expect(html).not.toMatch(/role="status"[^>]*>Loading|<main/);
  },
);

it("shows every loading state without inventing balances", () => {
  vi.stubGlobal("fetch", async () => Response.json(null));
  const html = renderToStaticMarkup(
    <OverviewLayout>
      <Overview />
    </OverviewLayout>,
  );
  expect(html).toContain("Overview");
  expect(html).not.toContain("Check API");
  expect(html).toMatch(/<h2[^>]*>Net worth<\/h2>/);
  expect(html.match(/Loading net worth…/g)).toHaveLength(1);
  expect(html.match(/role="status"[^>]*>Loading/g)).toHaveLength(4);
  expect(html).toContain("Loading accounts");
  expect(html).not.toContain("Unavailable");
  expect(html).toContain("Loading questions");
  expect(html).not.toMatch(/Loading (cash flow|spending|looking ahead)/);
  expect(html).not.toMatch(/local|synthetic/i);
  expect(html).not.toMatch(/\$\d/);
});

it("requires review of new runtime dependencies to keep data behind the API", () => {
  expect(Object.keys(pkg.dependencies).sort()).toEqual([
    "@finance/api-client",
    // Sign-in only. The wider supabase-js package could also query the database.
    "@supabase/auth-js",
    "echarts",
    "lucide-react",
    "next",
    "react",
    "react-dom",
  ]);
});
