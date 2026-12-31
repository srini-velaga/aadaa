"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Trends } from "../../(shell)/trends/trends";
import { CategoryList, useCategories } from "../../components/category-list";
import type { OverviewSource } from "../../components/overview/reports";
import { forecast, purchases } from "../looking-ahead/fixtures";
import { AS_OF, breakdown, merchants, vendors } from "./cash";
import { accounts, CARD, FIXTURES, pace, purchasesOf } from "./fixtures";
import { recaps } from "./recaps";

const none = { income: null, spending: null, net: null };

/** Two months of history, whatever the pace says. */
const flow = {
  as_of: "2026-12-18T13:25:00Z",
  currency: "USD" as const,
  coverage: { included: 1, total: 1, unavailable: [], unsupported: [] },
  warnings: [],
  total: { income: "8000.00", spending: "5260.00", net: "2740.00" },
  months: [
    { period: "2026-10", ...none, partial: true },
    {
      period: "2026-11",
      income: "4000.00",
      spending: "3120.00",
      net: "880.00",
      partial: false,
    },
    {
      period: "2026-12",
      income: "4000.00",
      spending: "2140.00",
      net: "1860.00",
      partial: true,
    },
  ],
  categories: [],
  excluded: [],
  matched_transfers: [],
  separate_transfers: [],
  transfers_to_review: [],
  cards_to_review: 0,
};

const HOUSE = { id: "house", name: "Synthetic house", kind: "other_asset" };
const LATER = AS_OF.replace(":25:", ":30:");
/** What fails works the second time, and an import can finish while the page is open. */
function later(recap: string) {
  return recap === "slow-recap"
    ? "missing"
    : recap === "importing"
      ? "signup"
      : recap === "undoing"
        ? "undone"
        : recap === "failing"
          ? "normal"
          : recap;
}

function start(name: string, recap: string) {
  let asked = 0;
  let read = 0;
  let listed = 0;
  const slowly = () =>
    new Promise<ReturnType<typeof pace>>((resolve) =>
      setTimeout(() => resolve(pace("below")), 2000),
    );
  const source: OverviewSource = {
    // Another month can have begun by then.
    loadPace: async () =>
      name === "old-api" || "offline" in window
        ? null
        : name === "february"
          ? pace("first")
          : // Worked out again when someone comes back.
            { ...pace("below")!, as_of: LATER },
    loadRecaps: async () => {
      if (recap === "slow")
        await new Promise((resolve) => setTimeout(resolve, 1500));
      if ("offline" in window) return null;
      if (recap === "slow-recap" && asked)
        await new Promise((resolve) => setTimeout(resolve, 5000));
      const known = recaps(asked++ ? later(recap) : recap);
      // Read before the month that has just finished.
      return known && recap === "outdated"
        ? { ...known, as_of: "2026-11-30T23:00:00Z" }
        : // Only the first and the third answer arrive.
          recap === "halfway" && asked === 2
          ? null
          : known;
    },
    loadCashFlow: async () =>
      recap === "two-days"
        ? {
            ...flow,
            coverage: {
              ...flow.coverage,
              total: 3,
              unavailable: [CARD, HOUSE.id],
            },
            warnings: [
              {
                code: "missing_transactions" as const,
                count: 2,
                message: "2 accounts have no transactions in this range.",
                account_ids: [CARD, HOUSE.id],
                transaction_ids: [],
              },
            ],
          }
        : flow,
    loadBreakdown: async (interval) => {
      if ("offline" in window) return null;
      if ("slowly" in window)
        await new Promise((resolve) =>
          setTimeout(resolve, Number((window as { slowly?: number }).slowly)),
        );
      const before = read++;
      if (recap === "no-flow" && !before) return null;
      if (["no-refresh", "old-flow"].includes(recap) && before === 1)
        return null;
      const known = breakdown(before ? later(recap) : recap, interval);
      return before ? { ...known, as_of: LATER } : known;
    },
    loadVendors: async (period, category) =>
      vendors(later(recap), period, category),
    loadMerchants: async (period) =>
      // The first answer fails, or the one after coming back.
      "offline" in window ||
      (recap === "no-merchants" && !listed++) ||
      (recap === "old-merchants" && listed++ === 1)
        ? null
        : merchants(later(recap), period),
    loadAlerts: async () => null,
    loadAhead: async () => forecast().ahead,
    loadRecurring: async () => forecast().recurring,
    loadAheadMonth: async (month) => purchases(month),
    loadOverview: async () => null,
    loadAccounts: async () => null,
    loadRecent: async () => null,
  };
  return {
    source,
    flow: source.loadCashFlow(),
    alerts: source.loadAlerts(),
    accounts: Promise.resolve(
      (recap === "two-days" ? [...accounts, HOUSE] : accounts).map(
        (account) => ({ ...account }),
      ) as never,
    ),
    pace: name === "loading" ? slowly() : Promise.resolve(pace(name)),
  };
}

function Scene({ name, recap }: { name: string; recap: string }) {
  const [props] = useState(() => start(name, recap));
  const categories = useCategories();
  // An own category that counts as income, beside the one that is built in.
  const own = { id: "own", label: "Freelance", spending: false, own: "income" };
  return recap === "own-income" ? (
    <CategoryList value={[...categories, own as never]}>
      <Trends {...props} />
    </CategoryList>
  ) : (
    <Trends {...props} />
  );
}

export function Preview() {
  const params = useSearchParams();
  const name = params.get("fixture") ?? "below";
  const recap = params.get("recap") ?? (purchasesOf(name) ? name : "normal");
  return (
    <main className="app-shell wrap py-6">
      <Scene name={name} recap={recap} key={name} />
      <nav className="mt-6 flex flex-wrap gap-4">
        {FIXTURES.map((fixture) => (
          <a key={fixture} className="underline" href={"?fixture=" + fixture}>
            {fixture}
          </a>
        ))}
      </nav>
    </main>
  );
}
