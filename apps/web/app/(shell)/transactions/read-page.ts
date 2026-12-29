import type { components } from "@finance/api-client";
import type {
  LoadTransactionsResult,
  MatchTotals,
  TransactionExclusion,
  TransactionQuery,
  TransactionRecord,
} from "../../components/transactions/transactions.types";
import { filterQuery } from "./filters";

// The demo's API can be from before RKI-223, without totals.
type Page = Omit<components["schemas"]["TransactionPage"], "totals"> &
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

function readTotals(totals: Page["totals"]): MatchTotals | undefined {
  if (!totals) return undefined;
  const { may_be_transfers, ...rest } = totals;
  return { ...rest, mayBeTransfers: may_be_transfers };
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
    if (response.status === 404 && filters.watch)
      return {
        ok: false,
        error: `You no longer watch ${filters.watch.name}. Clear the filters to see all transactions.`,
      };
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
        totals: readTotals(data.totals),
      },
    };
  } catch {
    return unavailable;
  }
}
