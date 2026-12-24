import type { components } from "@finance/api-client";
import type {
  LoadTransactionsResult,
  TransactionExclusion,
  TransactionQuery,
} from "../../components/transactions/transactions.types";
import { filterQuery } from "./filters";

type Page = components["schemas"]["TransactionPage"] &
  Partial<components["schemas"]["OwnTransactionPage"]>;

export function readExclusion(
  exclusion: Page["items"][number]["exclusion"],
): TransactionExclusion | null {
  return (
    exclusion && {
      kind: exclusion.kind,
      counterpartAccountId: exclusion.counterpart_account_id,
    }
  );
}

/** Turns one API page into the list's own shape, for demo and signed-in data. */
export async function readPage(
  { filters, cursor }: TransactionQuery,
  get: (
    query: ReturnType<typeof filterQuery> & { cursor?: string },
  ) => Promise<{ data?: Page; response: Response }>,
): Promise<LoadTransactionsResult> {
  const unavailable = {
    ok: false,
    error: "Transactions could not be loaded right now.",
  } as const;
  try {
    const { data, response } = await get({
      ...filterQuery(filters),
      cursor: cursor || undefined,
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
          exclusion: readExclusion(row.exclusion),
        })),
        nextCursor: data.next_cursor,
        coverageGaps: (data.unsaved ?? []).map((gap) => ({
          accountId: gap.account_id,
          count: gap.count,
        })),
      },
    };
  } catch {
    return unavailable;
  }
}
