"use client";

import { use, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Retry, useAnswer, useRequest } from "../../components/report";
import { NeedsReview } from "../../components/overview/needs-review";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import type { Recurring } from "../../components/overview/payments";
import type { TransactionAccountOption } from "../../components/transactions/transactions.types";
import { loadCashFlow, loadRecurring } from "../../overview";
import { loadTransactions } from "../../transactions";
import { categories, readFilters, transactionUrl } from "./filters";

export function TransactionsClient({
  accounts: names,
  flow,
  recurring,
}: {
  accounts: Promise<TransactionAccountOption[] | null>;
  flow: ReturnType<typeof loadCashFlow>;
  /** The list does not wait for it. */
  recurring: Promise<Recurring | null>;
}) {
  const accounts = use(names);
  const questions = useRequest(flow, loadCashFlow);
  const report = useAnswer(questions.request);
  const payments = useRequest(recurring, loadRecurring);
  const repeating = useAnswer(payments.request);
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
    if (
      location.pathname +
        location.search +
        (location.hash === "#review" ? "" : location.hash) !==
      url
    )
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
      retryRecurring={payments.retry}
      reviewCount={report?.transfers_to_review.length}
      review={
        report === undefined ? (
          <p role="status">Loading questions…</p>
        ) : report === null ? (
          <Retry name="Questions to review" retry={questions.retry} />
        ) : (
          <NeedsReview
            review={{ transfers: report.transfers_to_review, cards: [] }}
            accounts={accounts}
            showEmpty
          />
        )
      }
      startAtResults={transactionUrl(entry.filters) !== "/transactions"}
    />
  );
}
