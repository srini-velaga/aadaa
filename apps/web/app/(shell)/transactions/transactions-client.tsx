"use client";

import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import type { TransactionAccountOption } from "../../components/transactions/transactions.types";
import { loadTransactions } from "../../transactions";
import { categories, readFilters, transactionUrl } from "./filters";

export function TransactionsClient({
  accounts,
}: {
  accounts: readonly TransactionAccountOption[] | null;
}) {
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
    />
  );
}
