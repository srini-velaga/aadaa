"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Trends } from "../../(shell)/trends/trends";
import type { OverviewSource } from "../../components/overview/reports";
import { breakdown, vendors } from "../cash-flow/fixtures";
import { forecast, purchases } from "../looking-ahead/fixtures";
import { accounts, FIXTURES, pace } from "./fixtures";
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

function start(name: string, recap: string) {
  let asked = 0;
  const slowly = () =>
    new Promise<ReturnType<typeof pace>>((resolve) =>
      setTimeout(() => resolve(pace("below")), 2000),
    );
  const source: OverviewSource = {
    loadPace: async () => (name === "old-api" ? null : pace("below")),
    // One that fails works the second time.
    loadRecaps: async () => recaps(asked++ ? "normal" : recap),
    loadCashFlow: async () => flow,
    loadBreakdown: async (interval) => breakdown("normal", interval),
    loadVendors: async (period, category) =>
      vendors("normal", period, category),
    loadAlerts: async () => null,
    loadAhead: async () => forecast(),
    loadAheadMonth: async (month) => purchases(month),
    loadOverview: async () => null,
    loadAccounts: async () => null,
    loadHoldings: async () => null,
  };
  return {
    source,
    flow: source.loadCashFlow(),
    alerts: source.loadAlerts(),
    accounts: Promise.resolve(
      accounts.map((account) => ({ ...account })) as never,
    ),
    pace: name === "loading" ? slowly() : Promise.resolve(pace(name)),
  };
}

function Scene({ name, recap }: { name: string; recap: string }) {
  const [props] = useState(() => start(name, recap));
  return <Trends {...props} />;
}

export function Preview() {
  const params = useSearchParams();
  const name = params.get("fixture") ?? "below";
  return (
    <main className="app-shell wrap py-6">
      <Scene name={name} recap={params.get("recap") ?? "normal"} key={name} />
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
