"use client";

import { useState } from "react";
import { RotateCcw } from "lucide-react";
import {
  TransactionExplorer,
  syntheticTransactionAccounts,
  syntheticTransactionCategories,
  type TransactionExplorerProps,
} from "../../components/transactions";
import { createMockTransactionSource } from "./mock-source";

const SCENARIOS = {
  normal: "Everything works",
  slow: "Slow responses",
  loading: "Still loading",
  empty: "Nothing recorded",
  partial: "One account out of date",
  failed: "First load fails once",
  moreFails: "Load more fails once",
  saveFails: "Category save fails once",
  saveUnconfirmed: "Category save loses its response once",
  leaveOutFails: "Leaving out fails once",
  leaveOutUnconfirmed: "Leaving out loses its response once",
} as const;

type Scenario = keyof typeof SCENARIOS;

const SHORT_DELAY_MS = 150;
const SLOW_DELAY_MS = 1500;

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function createCallbacks(
  scenario: Scenario,
): Pick<
  TransactionExplorerProps,
  "onLoadPage" | "onUpdateCategory" | "onUpdateLeftOut"
> {
  const source = createMockTransactionSource({
    transactions: scenario === "empty" ? [] : undefined,
    coverageGaps:
      scenario === "partial"
        ? [
            {
              accountId: "acct-synth-credit-card",
              lastUpdatedDate: "2026-12-19",
            },
          ]
        : [],
  });
  const delay = scenario === "slow" ? SLOW_DELAY_MS : SHORT_DELAY_MS;
  let failuresLeft = 1;

  return {
    async onLoadPage(query, signal) {
      if (scenario === "loading") await new Promise(() => {});
      await wait(delay);
      const fails =
        (scenario === "failed" && query.cursor === null) ||
        (scenario === "moreFails" && query.cursor !== null);
      // React's development double mount aborts one request, which must not use up the failure.
      if (fails && failuresLeft > 0 && !signal.aborted) {
        failuresLeft -= 1;
        return {
          ok: false,
          error:
            query.cursor === null
              ? "Transactions could not be loaded right now."
              : "More transactions could not be loaded. The ones above are unchanged.",
        };
      }
      return source.loadPage(query);
    },
    async onUpdateCategory(input) {
      await wait(delay);
      if (scenario === "saveFails" && failuresLeft > 0) {
        failuresLeft -= 1;
        return {
          ok: false,
          error: "The category was not saved. Your choice is still selected.",
        };
      }
      const result = source.updateCategory(input);
      if (scenario === "saveUnconfirmed" && failuresLeft > 0) {
        failuresLeft -= 1;
        throw new Error("Simulated lost response");
      }
      return result;
    },
    async onUpdateLeftOut(input) {
      await wait(delay);
      if (scenario === "leaveOutFails" && failuresLeft > 0) {
        failuresLeft -= 1;
        return { ok: false, error: "Your choice was not saved. Try again." };
      }
      const result = source.updateLeftOut(input);
      if (scenario === "leaveOutUnconfirmed" && failuresLeft > 0) {
        failuresLeft -= 1;
        throw new Error("Simulated lost response");
      }
      return result;
    },
  };
}

export function TransactionsPreviewClient() {
  const [session, setSession] = useState(() => ({
    key: 0,
    scenario: "normal" as Scenario,
    callbacks: createCallbacks("normal"),
  }));

  function start(scenario: Scenario) {
    setSession((previous) => ({
      key: previous.key + 1,
      scenario,
      callbacks: createCallbacks(scenario),
    }));
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-3 rounded-3xl border border-dashed border-muted p-4 sm:px-6">
        <div className="min-w-0 flex-1 basis-56">
          <label
            htmlFor="preview-scenario"
            className="block text-sm font-medium text-ink"
          >
            Preview scenario
          </label>
          <select
            id="preview-scenario"
            value={session.scenario}
            onChange={(event) => start(event.target.value as Scenario)}
            className="mt-1.5 block min-h-11 w-full min-w-0 rounded-xl border border-muted bg-white px-3.5 py-2.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            {Object.entries(SCENARIOS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          onClick={() => start(session.scenario)}
          className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border border-muted bg-white px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          <RotateCcw size={16} aria-hidden />
          Reset
        </button>
      </div>

      <TransactionExplorer
        key={session.key}
        accounts={syntheticTransactionAccounts}
        categories={syntheticTransactionCategories}
        {...session.callbacks}
      />
    </div>
  );
}
