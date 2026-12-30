import type {
  LoadTransactionsResult,
  TransactionFilters,
  TransactionPage,
  TransactionQuery,
  TransactionRecord,
} from "./transactions.types";

/** Reads the list from its start until it has this many rows, as one page. */
export async function reloadPages(
  load: (
    query: TransactionQuery,
    signal: AbortSignal,
  ) => Promise<LoadTransactionsResult>,
  filters: TransactionFilters,
  count: number,
  signal: AbortSignal,
): Promise<LoadTransactionsResult> {
  let result = await load({ filters, cursor: null }, signal);
  const rows = new Map(
    result.ok ? result.page.items.map((item) => [item.id, item]) : [],
  );
  while (
    result.ok &&
    result.page.nextCursor !== null &&
    rows.size < count &&
    !signal.aborted
  ) {
    result = await load({ filters, cursor: result.page.nextCursor }, signal);
    if (result.ok)
      for (const item of result.page.items) rows.set(item.id, item);
  }
  // The totals and gaps of the last page are the newest, and cover every page.
  return result.ok
    ? { ok: true, page: { ...result.page, items: [...rows.values()] } }
    : result;
}

/**
 * Whether a transaction is gone from the list. One that others pushed past the rows
 * that were read may still be in it.
 */
export function hasLeft(
  { items, nextCursor }: TransactionPage,
  { id, status, date }: TransactionRecord,
) {
  if (items.some((item) => item.id === id)) return false;
  if (nextCursor === null) return true;
  const last = items.at(-1);
  if (!last) return false;
  // Pending ones come first, and then the newest.
  return last.status === status ? last.date < date : status === "pending";
}
