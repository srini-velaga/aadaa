"use client";

import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useAnswer } from "../../components/report";
import {
  MonthlySpending,
  useSpending,
} from "../../components/spending/monthly-spending";
import type { SpendingRequests } from "../../components/spending/source";
import { NeedsReview } from "../../components/overview/needs-review";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import type { Recurring } from "../../components/overview/payments";
import type { TransactionAccountOption } from "../../components/transactions/transactions.types";
import { loadCashFlow, loadMonth } from "../../overview";
import { loadTransactions } from "../../transactions";
import { categories, readFilters, transactionUrl } from "./filters";

const source = { loadCashFlow, loadMonth };

export function DemoSpending({
  accounts,
  ...initial
}: SpendingRequests & {
  accounts: Promise<TransactionAccountOption[] | null>;
}) {
  const { flow, month, retryFlow, retryMonth } = useSpending(source, initial);
  const names = useAnswer(accounts) ?? null;
  const report = useAnswer(flow);
  return (
    <>
      <MonthlySpending
        flow={flow}
        month={month}
        retryFlow={retryFlow}
        retryMonth={retryMonth}
        accounts={names}
      />
      {/* Shown from the report, because nothing can be answered in the demo. */}
      {report && (
        <div className="mt-8 empty:hidden">
          <NeedsReview
            review={{ transfers: report.transfers_to_review, cards: [] }}
            accounts={names}
          />
        </div>
      )}
    </>
  );
}

export function TransactionsClient({
  accounts,
  recurring,
}: {
  accounts: readonly TransactionAccountOption[] | null;
  /** The list does not wait for it. */
  recurring: Promise<Recurring | null>;
}) {
  const repeating = useAnswer(recurring);
  const params = useSearchParams();
  const [entry, setEntry] = useState(() => ({
    filters: readFilters(params),
    key: 0,
  }));
  // The explorer already applies its own changes. Only external navigation
  // should reset its draft, pending debounce and cursor.
  const appliedUrl = useRef(transactionUrl(entry.filters));
  useEffect(() => {
    const filters = readFilters(params);
    const url = transactionUrl(filters);
    if (location.pathname + location.search + location.hash !== url)
      history.replaceState(null, "", url);
    if (appliedUrl.current !== url) {
      appliedUrl.current = url;
      setEntry((previous) => ({ filters, key: previous.key + 1 }));
    }
  }, [params]);

  return (
    <TransactionExplorer
      key={entry.key}
      accounts={accounts}
      categories={categories}
      initialFilters={entry.filters}
      onFiltersChange={(filters) => {
        appliedUrl.current = transactionUrl(filters);
        history.pushState(null, "", appliedUrl.current);
      }}
      onLoadPage={(query) => loadTransactions(query)}
      recurring={repeating}
      startAtResults={transactionUrl(entry.filters) !== "/transactions"}
    />
  );
}
