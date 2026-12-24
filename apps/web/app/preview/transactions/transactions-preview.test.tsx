import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  EMPTY_TRANSACTION_FILTERS,
  UNCATEGORIZED_FILTER,
  syntheticTransactions,
  type TransactionFilters,
  type TransactionRecord,
} from "../../components/transactions";
import { createMockTransactionSource } from "./mock-source";
import TransactionsPreviewPage from "./page";

function pageOf(
  source: ReturnType<typeof createMockTransactionSource>,
  filters: Partial<TransactionFilters> = {},
  cursor: string | null = null,
) {
  const result = source.loadPage({
    filters: { ...EMPTY_TRANSACTION_FILTERS, ...filters },
    cursor,
  });
  if (!result.ok) throw new Error(result.error);
  return result.page;
}

function readAll(
  source: ReturnType<typeof createMockTransactionSource>,
  filters: Partial<TransactionFilters> = {},
): TransactionRecord[] {
  const items: TransactionRecord[] = [];
  let cursor: string | null = null;
  do {
    const page = pageOf(source, filters, cursor);
    items.push(...page.items);
    cursor = page.nextCursor;
  } while (cursor !== null);
  return items;
}

describe("mock transaction source", () => {
  it("pages through same-day transactions without omissions or repeats", () => {
    const sameDay = Array.from({ length: 11 }, (_, index) => ({
      ...syntheticTransactions[0],
      id: `txn-same-day-${String(index).padStart(2, "0")}`,
      status: "posted" as const,
      date: "2026-12-10",
    }));
    const source = createMockTransactionSource({
      transactions: sameDay,
      pageSize: 3,
    });
    const ids = readAll(source).map((item) => item.id);
    expect(ids).toHaveLength(11);
    expect(new Set(ids)).toEqual(new Set(sameDay.map((item) => item.id)));
  });

  it("continues from the same place when a category edit removes an earlier match", () => {
    const source = createMockTransactionSource({ pageSize: 2 });
    const groceries = readAll(source, { categoryId: "groceries" });
    expect(groceries.length).toBeGreaterThan(3);

    const first = pageOf(source, { categoryId: "groceries" });
    source.updateCategory({
      transactionId: first.items[0].id,
      categoryOverride: "dining",
    });
    const second = pageOf(
      source,
      { categoryId: "groceries" },
      first.nextCursor,
    );
    expect(second.items[0].id).toBe(groceries[2].id);
  });

  it("combines search, date, account, status and category filters", () => {
    const source = createMockTransactionSource();
    const all = readAll(source);
    expect(all).toHaveLength(syntheticTransactions.length);

    const found = readAll(source, { search: "CEDAR mark" });
    expect(found.map((item) => item.merchant)).toEqual(
      Array.from({ length: 5 }, () => "Cedar Market"),
    );
    const pending = readAll(source, { status: "pending" });
    expect(pending.map((item) => item.status)).toEqual([
      "pending",
      "pending",
      "pending",
    ]);
    const ranged = readAll(source, {
      dateFrom: "2026-12-10",
      dateTo: "2026-12-15",
    });
    expect(ranged.length).toBeGreaterThan(0);
    expect(
      ranged.every(
        (item) => item.date >= "2026-12-10" && item.date <= "2026-12-15",
      ),
    ).toBe(true);

    const combined = readAll(source, {
      accountId: "acct-synth-credit-card",
      categoryId: "groceries",
      status: "posted",
    });
    expect(combined.length).toBeGreaterThan(0);
    expect(combined.length).toBeLessThan(all.length);
    expect(readAll(source, { search: "no such merchant" })).toEqual([]);
  });

  it("filters by the category a person chose and by uncategorized", () => {
    const source = createMockTransactionSource();
    const [target] = readAll(source, { categoryId: UNCATEGORIZED_FILTER });
    expect(target.providerCategory).toBeNull();

    source.updateCategory({
      transactionId: target.id,
      categoryOverride: "travel",
    });
    const moved = readAll(source, { categoryId: "travel" }).find(
      (item) => item.id === target.id,
    );
    expect(moved?.categoryOverride).toBe("travel");
    expect(moved?.providerCategory).toBeNull();
    expect(
      readAll(source, { categoryId: UNCATEGORIZED_FILTER }).map((t) => t.id),
    ).not.toContain(target.id);
  });

  it("rejects a cursor it did not issue", () => {
    const source = createMockTransactionSource();
    const result = source.loadPage({
      filters: EMPTY_TRANSACTION_FILTERS,
      cursor: "not-a-cursor",
    });
    expect(result.ok).toBe(false);
  });
});

describe("transactions preview page", () => {
  it("renders the page shell and starts in a loading state", () => {
    const html = renderToStaticMarkup(<TransactionsPreviewPage />);
    expect(html).toMatch(/<h1[^>]*>\s*Transactions\s*<\/h1>/);
    expect(html).toContain("Synthetic preview");
    expect(html).toContain("Loading transactions");
    expect(html).not.toContain("No transactions");
  });
});
