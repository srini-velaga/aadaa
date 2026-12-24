"use server";

import { createApiClient } from "@finance/api-client";
import { filterQuery } from "./(shell)/transactions/filters";
import type {
  LoadTransactionsResult,
  TransactionQuery,
  TransactionAccountOption,
} from "./components/transactions/transactions.types";

function demoClient() {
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

export async function loadTransactions({
  filters,
  cursor,
}: TransactionQuery): Promise<LoadTransactionsResult> {
  const unavailable = {
    ok: false,
    error: "Transactions could not be loaded right now.",
  } as const;
  try {
    const api = demoClient();
    const { data, response } = await api.GET("/v1/demo/transactions", {
      params: {
        query: { ...filterQuery(filters), cursor: cursor || undefined },
      },
      ...requestOptions(),
    });
    if (response.status === 404 && filters.accountId)
      return {
        ok: false,
        error:
          "Account not found. Clear the account filter to see all accounts.",
      };
    if (!response.ok || !data) return unavailable;
    return {
      ok: true,
      page: {
        items: data.items.map((row) => ({
          id: row.id,
          accountId: row.account_id,
          merchant: row.merchant,
          amount: row.amount,
          currency: row.currency,
          date: row.posted_on,
          status: row.status,
          providerCategory: row.provider_category,
          categoryOverride: row.category_override,
          exclusion: row.exclusion
            ? {
                kind: row.exclusion.kind,
                counterpartAccountId: row.exclusion.counterpart_account_id,
              }
            : null,
        })),
        nextCursor: data.next_cursor,
        coverageGaps: [],
      },
    };
  } catch {
    return unavailable;
  }
}
