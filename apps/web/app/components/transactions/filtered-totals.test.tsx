import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { FilteredTotals } from "./filtered-totals";
import { hasLeft, reloadPages } from "./reload-pages";
import {
  explorerReducer,
  initialExplorerState,
  type ExplorerState,
} from "./transaction-explorer.state";
import { EMPTY_TRANSACTION_FILTERS } from "./transactions.filters";
import { syntheticTransactions } from "./transactions.fixtures";
import type {
  LoadTransactionsResult,
  MatchTotals,
  TransactionPage,
  TransactionQuery,
} from "./transactions.types";

const coffee: MatchTotals = {
  matches: 63,
  counted: 63,
  moves: 0,
  currency: "USD",
  income: "0",
  spending: "300",
  net: "-300",
  excluded: [],
  mayBeTransfers: 0,
};
const nothing = { counted: 0, income: null, spending: null, net: null };

function show(changes: Partial<ExplorerState>) {
  return renderToStaticMarkup(
    <FilteredTotals
      state={{ ...initialExplorerState, phase: "ready", ...changes }}
      onRetry={() => {}}
    />,
  );
}

const words = (html: string) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .trim();

describe("totals of the matches", () => {
  it("shows what was spent, received and the difference", () => {
    expect(words(show({ totals: coffee }))).toBe(
      "$300.00 spent 63 transactions Spent $300.00 Income $0.00 Net -$300.00 Refunds lower what you spent.",
    );
  });

  it("keeps purchases, refunds and money received apart", () => {
    const head = (income: string, spending: string) =>
      show({ totals: { ...coffee, income, spending } }).match(
        /<strong[^>]*>(.*?)<\/strong>/,
      )?.[1];
    expect(head("2400", "1255.4")).toBe("$1,255.40 spent · $2,400.00 received");
    expect(head("2400", "0")).toBe("$2,400.00 received");
    expect(head("0", "-20.25")).toBe("$20.25 refunded");
    expect(head("-50", "0")).toBe("$50.00 of income returned");
    // Cancelled out, which is a known zero.
    expect(head("0", "0.00")).toBe("$0.00 spent");
  });

  it("keeps their place while other filters load, but not their amounts", () => {
    const loading = { phase: "loading" } as const;
    const next = explorerReducer(
      { ...initialExplorerState, totals: coffee, expectTotals: true },
      {
        type: "queryStarted",
        requestId: 1,
        filters: EMPTY_TRANSACTION_FILTERS,
      },
    );
    expect(next.totals).toBeUndefined();
    expect(show(next)).toMatch(
      /^<div aria-hidden="true" class="h-17[^>]*><\/div>$/,
    );
    // An older API sends none, so there is nothing to wait for.
    expect(show(loading)).toBe("");
  });

  it("tells no match, nothing counted and unavailable apart", () => {
    const pending = { kind: "pending", count: 2 } as const;
    expect(show({ totals: { ...coffee, ...nothing, matches: 0 } })).toBe("");
    const uncounted = words(
      show({
        totals: { ...coffee, ...nothing, matches: 2, excluded: [pending] },
      }),
    );
    expect(uncounted).toContain(
      "Nothing posted yet 2 transactions · 2 pending",
    );
    expect(uncounted).toContain("Not counted Pending 2");
    expect(uncounted).not.toContain("$");
    // An older API sends none.
    expect(show({ totals: undefined })).toBe("");
    expect(show({ totals: coffee, phase: "loading" })).toBe("");
  });

  it("says what is left out, may change or is missing", () => {
    const html = words(
      show({
        totals: {
          ...coffee,
          matches: 1068,
          excluded: [
            { kind: "internal_transfer", count: 1004 },
            { kind: "left_out_by_owner", count: 1 },
          ],
          mayBeTransfers: 1,
        },
        coverageGaps: [{ accountId: "a", count: 1 }],
      }),
    );
    expect(html).toContain(
      "1,068 transactions · 1,004 moved · 1 not counted · 1 to review",
    );
    expect(html).toContain("Transfers between your accounts 1,004");
    expect(html).toContain("Left out by you 1");
    expect(html).toContain("1 transaction counted here may be a transfer.");
    expect(html).toContain("Partial: some transactions missing");
  });

  it("fades old totals while they are read again and drops them if that fails", () => {
    expect(show({ totals: coffee, refresh: "loading" })).toContain(
      'aria-busy="true" class="opacity-60"',
    );
    const failed = words(show({ totals: undefined, refresh: "failed" }));
    expect(failed).toBe("The list could not be updated. Try again");
  });
});

const [first, second, third] = syntheticTransactions;
const page = (changes: Partial<TransactionPage> = {}): TransactionPage => ({
  items: [first, second],
  nextCursor: null,
  coverageGaps: [],
  totals: coffee,
  ...changes,
});

describe("reading the same list again", () => {
  const start = (state: ExplorerState, requestId: number) =>
    explorerReducer(state, {
      type: "queryStarted",
      requestId,
      filters: EMPTY_TRANSACTION_FILTERS,
    });
  const loaded = explorerReducer(start(initialExplorerState, 1), {
    type: "pageLoaded",
    requestId: 1,
    page: page(),
  });
  const refreshing = explorerReducer(loaded, {
    type: "refreshStarted",
    requestId: 2,
    more: false,
  });

  it("keeps rows and totals until both can change together", () => {
    expect(refreshing).toMatchObject({
      phase: "ready",
      items: [first, second],
      totals: coffee,
      refresh: "loading",
    });
    const totals = { ...coffee, matches: 62, spending: "295" };
    const done = explorerReducer(refreshing, {
      type: "refreshed",
      requestId: 2,
      page: page({ items: [second, third], totals }),
    });
    expect(done).toMatchObject({
      items: [second, third],
      totals,
      refresh: "idle",
    });
    // An open window still finds the row that left.
    expect(done.known[first.id]).toEqual(first);
  });

  it("never shows totals under other filters, or from before a change", () => {
    const newer = start(refreshing, 3);
    expect(newer.totals).toBeUndefined();
    for (const type of ["refreshed", "pageLoaded"] as const)
      expect(explorerReducer(newer, { type, requestId: 2, page: page() })).toBe(
        newer,
      );
    expect(
      explorerReducer(refreshing, {
        type: "refreshFailed",
        requestId: 2,
        error: "x",
      }),
    ).toMatchObject({
      items: [first, second],
      totals: undefined,
      refresh: "failed",
      more: "idle",
    });
  });

  it("keeps a change that was saved while it was reading", () => {
    const changed = explorerReducer(refreshing, {
      type: "changeSaved",
      transactionId: first.id,
      change: { categoryOverride: "dining" },
    });
    const done = explorerReducer(changed, {
      type: "refreshed",
      requestId: 2,
      page: page(),
    });
    expect(done.items[0].categoryOverride).toBe("dining");
  });

  it("reads as many rows as there were, and takes the newest totals", async () => {
    const pages: Record<string, TransactionPage> = {
      "": page({ items: [first], nextCursor: "b" }),
      b: page({ items: [second], nextCursor: "c", totals: undefined }),
      c: page({ items: [third] }),
    };
    const load = vi.fn(
      async ({
        cursor,
      }: TransactionQuery): Promise<LoadTransactionsResult> => ({
        ok: true,
        page: pages[cursor ?? ""],
      }),
    );
    const { signal } = new AbortController();
    const read = (count: number) =>
      reloadPages(load, EMPTY_TRANSACTION_FILTERS, count, signal);
    expect(await read(2)).toEqual({
      ok: true,
      page: page({ nextCursor: "c", totals: undefined }),
    });
    expect(load).toHaveBeenCalledTimes(2);
    expect(await read(9)).toMatchObject({
      page: { items: [first, second, third], nextCursor: null, totals: coffee },
    });
    load.mockResolvedValueOnce({ ok: true, page: pages[""] });
    load.mockResolvedValueOnce({ ok: false, error: "x" });
    expect(await read(2)).toEqual({ ok: false, error: "x" });
  });
});

describe("a row after its category changed", () => {
  const [some] = syntheticTransactions;
  const row = (id: string, date: string, pending = false) => ({
    ...some,
    id,
    date,
    status: pending ? ("pending" as const) : ("posted" as const),
  });
  const page = (
    items: TransactionPage["items"],
    nextCursor: string | null = "more",
  ): TransactionPage => ({ items, nextCursor, coverageGaps: [] });
  const changed = row("changed", "2026-05-10");

  it("has left when the list went past its place, or ended", () => {
    const newer = row("a", "2026-05-12");
    expect(hasLeft(page([newer], null), changed)).toBe(true);
    expect(hasLeft(page([]), changed)).toBe(false);
    expect(hasLeft(page([newer, row("b", "2026-05-09")]), changed)).toBe(true);
    const pending = row("changed", "2026-05-10", true);
    expect(hasLeft(page([row("a", "2026-05-12")]), pending)).toBe(true);
  });

  it("may only have moved down when newer ones arrived", () => {
    expect(hasLeft(page([changed], null), changed)).toBe(false);
    for (const last of [
      row("a", "2026-05-12"),
      row("a", "2026-05-10"),
      row("a", "2026-05-01", true),
    ])
      expect(hasLeft(page([last]), changed)).toBe(false);
  });
});
