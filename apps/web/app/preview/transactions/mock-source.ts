import {
  matchesCategoryFilter,
  syntheticTransactions,
  type LoadTransactionsResult,
  type TransactionCoverageGap,
  type TransactionExclusion,
  type TransactionFilters,
  type TransactionQuery,
  type TransactionRecord,
  type UpdateCategoryInput,
  type UpdateCategoryResult,
  type UpdateLeftOutInput,
  type UpdateLeftOutResult,
} from "../../components/transactions";

const CURSOR_PREFIX = "demo.";

interface MockSourceOptions {
  transactions?: readonly TransactionRecord[];
  pageSize?: number;
  coverageGaps?: readonly TransactionCoverageGap[];
}

/** Pending first, then newest first. The ID separates same-day transactions. */
function sortKey(transaction: TransactionRecord): string {
  const rank = transaction.status === "pending" ? "1" : "0";
  return `${rank}|${transaction.date}|${transaction.id}`;
}

function readCursor(cursor: string): string | null {
  if (!cursor.startsWith(CURSOR_PREFIX)) return null;
  try {
    return atob(cursor.slice(CURSOR_PREFIX.length));
  } catch {
    return null;
  }
}

function matches(
  transaction: TransactionRecord,
  filters: TransactionFilters,
): boolean {
  const search = filters.search.trim().toLowerCase();
  return (
    (transaction.merchant ?? "").toLowerCase().includes(search) &&
    (!filters.accountId || transaction.accountId === filters.accountId) &&
    (!filters.dateFrom || transaction.date >= filters.dateFrom) &&
    (!filters.dateTo || transaction.date <= filters.dateTo) &&
    (!filters.status || transaction.status === filters.status) &&
    matchesCategoryFilter(transaction, filters.categoryId)
  );
}

/** In-memory stand-in for the transactions API. Each source keeps its own edits. */
export function createMockTransactionSource({
  transactions = syntheticTransactions,
  pageSize = 10,
  coverageGaps = [],
}: MockSourceOptions = {}) {
  const sorted = [...transactions].sort((a, b) =>
    sortKey(a) < sortKey(b) ? 1 : -1,
  );
  const overrides = new Map<string, string | null>();
  const leftOut = new Set<string>();

  function exclusionOf(item: TransactionRecord): TransactionExclusion | null {
    return leftOut.has(item.id)
      ? { kind: "left_out_by_owner", counterpartAccountId: null }
      : item.exclusion;
  }

  return {
    loadPage({ filters, cursor }: TransactionQuery): LoadTransactionsResult {
      const after = cursor === null ? null : readCursor(cursor);
      if (cursor !== null && after === null) {
        return { ok: false, error: "These results expired. Reload the list." };
      }
      const remaining = sorted
        .map((item) => ({
          ...item,
          categoryOverride: overrides.has(item.id)
            ? (overrides.get(item.id) ?? null)
            : item.categoryOverride,
          exclusion: exclusionOf(item),
        }))
        .filter(
          (item) =>
            (after === null || sortKey(item) < after) && matches(item, filters),
        );
      const items = remaining.slice(0, pageSize);
      return {
        ok: true,
        page: {
          items,
          nextCursor:
            remaining.length > items.length
              ? CURSOR_PREFIX + btoa(sortKey(items[items.length - 1]))
              : null,
          coverageGaps: coverageGaps.filter(
            (gap) => !filters.accountId || gap.accountId === filters.accountId,
          ),
        },
      };
    },

    updateCategory({
      transactionId,
      categoryOverride,
    }: UpdateCategoryInput): UpdateCategoryResult {
      if (!sorted.some((item) => item.id === transactionId)) {
        return { ok: false, error: "This transaction is no longer available." };
      }
      overrides.set(transactionId, categoryOverride);
      return { ok: true };
    },

    updateLeftOut({
      transactionId,
      leftOut: leaveOut,
    }: UpdateLeftOutInput): UpdateLeftOutResult {
      const item = sorted.find(({ id }) => id === transactionId);
      if (!item)
        return { ok: false, error: "This transaction is no longer available." };
      if (leaveOut) leftOut.add(transactionId);
      else leftOut.delete(transactionId);
      return { ok: true, exclusion: exclusionOf(item) };
    },
  };
}
