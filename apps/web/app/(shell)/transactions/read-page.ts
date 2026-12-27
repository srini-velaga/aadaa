import type { components } from "@finance/api-client";
import { EMPTY_TRANSACTION_FILTERS } from "../../components/transactions/transactions.filters";
import type {
  LoadTransactionsResult,
  TransactionExclusion,
  TransactionPage,
  TransactionQuery,
  TransactionRecord,
} from "../../components/transactions/transactions.types";
import { filterQuery } from "./filters";

type Page = components["schemas"]["TransactionPage"] &
  Partial<components["schemas"]["OwnTransactionPage"]>;

type Newer =
  "transfers" | "rule_keyword" | "automatic_category" | "unlinked_card";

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

export function readRow(
  // The demo's API can be from before RKI-109, RKI-186, RKI-190 and RKI-191.
  row: Omit<Page["items"][number], Newer> &
    Partial<Pick<Page["items"][number], Newer>>,
): TransactionRecord {
  return {
    id: row.id,
    accountId: row.account_id,
    merchant: row.merchant,
    amount: row.amount,
    currency: row.currency,
    date: row.posted_on,
    status: row.status,
    providerCategory: row.provider_category,
    categoryOverride: row.category_override,
    ruleCategory: row.rule_category,
    ruleKeyword: row.rule_keyword,
    automaticCategory: row.automatic_category,
    exclusion: readExclusion(row.exclusion),
    unlinkedCard: row.unlinked_card,
    transfers: row.transfers?.map(({ other, ...pair }) => ({
      outflowId: pair.outflow_id,
      inflowId: pair.inflow_id,
      other: {
        id: other.id,
        accountId: other.account_id,
        merchant: other.merchant,
        amount: other.amount,
        currency: other.currency,
        date: other.posted_on,
      },
      state: pair.state,
      accepted: pair.accepted,
    })),
  };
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
        items: data.items.map(readRow),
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

/** The newest posted transactions, for Overview. Null when they could not be loaded. */
export async function readLatest(
  get: (
    query: ReturnType<typeof filterQuery> & { limit: number },
  ) => ReturnType<Parameters<typeof readPage>[1]>,
): Promise<TransactionPage | null> {
  const result = await readPage(
    {
      filters: { ...EMPTY_TRANSACTION_FILTERS, status: "posted" },
      cursor: null,
    },
    (query) => get({ ...query, limit: 6 }),
  );
  return result.ok ? result.page : null;
}
