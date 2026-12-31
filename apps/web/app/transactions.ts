"use server";

import { createApiClient } from "@finance/api-client";
import { readPage } from "./(shell)/transactions/read-page";
import { signInConfig } from "./session/config";
import type {
  LoadTransactionsResult,
  TransactionQuery,
  TransactionAccountOption,
  TransactionRecord,
} from "./components/transactions/transactions.types";
import { EMPTY_TRANSACTION_FILTERS } from "./components/transactions/transactions.filters";

function demoClient() {
  // Anyone can call these actions, on the private website too. See read.ts.
  if (signInConfig()) throw new Error("The private website has no demo data");
  return createApiClient(process.env.API_BASE_URL ?? "http://127.0.0.1:8000");
}

function requestOptions() {
  return { cache: "no-store", signal: AbortSignal.timeout(10_000) } as const;
}

export async function loadAccounts(): Promise<
  TransactionAccountOption[] | null
> {
  try {
    const { data, response } = await demoClient().GET(
      "/v1/demo/accounts",
      requestOptions(),
    );
    if (!response.ok || !data) return null;
    return data.map(({ id, name }) => ({ id, name }));
  } catch {
    return null;
  }
}

export async function loadTransactions(
  request: TransactionQuery,
): Promise<LoadTransactionsResult> {
  return readPage(request, (query) =>
    demoClient().GET("/v1/demo/transactions", {
      params: { query },
      ...requestOptions(),
    }),
  );
}

/** The first page, which starts with the newest ones. */
export async function loadRecent(): Promise<TransactionRecord[] | null> {
  const answer = await loadTransactions({
    filters: EMPTY_TRANSACTION_FILTERS,
    cursor: null,
  });
  return answer.ok ? answer.page.items.slice(0, 10) : null;
}
