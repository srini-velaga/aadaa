import type {
  LoadTransactionsResult,
  TransactionFilters,
  TransactionQuery,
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
