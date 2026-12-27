import { afterEach, expect, it, vi } from "vitest";
import { loadAccounts, loadTransactions } from "../../transactions";
import {
  categories,
  filterQuery,
  readCategory,
  readFilters,
  transactionUrl,
  withOwn,
} from "./filters";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("loads demo account names with the same ten second timeout as rows", async () => {
  const timeout = vi.spyOn(AbortSignal, "timeout");
  const fetch = vi.fn(async (request: Request) =>
    new URL(request.url).pathname === "/v1/demo/accounts"
      ? Response.json([
          { id: "a", name: "Synthetic checking", currency: "USD" },
        ])
      : Response.json({ items: [], next_cursor: null }),
  );
  vi.stubGlobal("fetch", fetch);
  expect(await loadAccounts()).toEqual([
    { id: "a", name: "Synthetic checking" },
  ]);
  expect(fetch.mock.calls[0][0].cache).toBe("no-store");
  await loadTransactions({
    filters: readFilters(new URLSearchParams()),
    cursor: null,
  });
  expect(timeout.mock.calls).toEqual([[10000], [10000]]);
});

it("distinguishes unavailable accounts from an empty list and still loads rows", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValueOnce(Response.json({ items: [], next_cursor: null }))
      .mockResolvedValueOnce(Response.json([])),
  );
  expect(await loadAccounts()).toBeNull();
  expect(
    await loadTransactions({
      filters: readFilters(new URLSearchParams()),
      cursor: null,
    }),
  ).toMatchObject({ ok: true });
  expect(await loadAccounts()).toEqual([]);
});

it("round trips only filters and shows an inclusive To date", () => {
  const link =
    "/transactions?account_id=00000000-0000-0000-0000-000000000065&start=2024-02-29&end=2024-03-01&category=fees&status=posted&search=Tea+%26+Co";
  const filters = readFilters(
    new URL(link + "&cursor=x&limit=1&owner_id=y", "http://localhost")
      .searchParams,
  );
  expect(filters.dateTo).toBe("2024-02-29");
  expect(transactionUrl(filters)).toBe(link);
});

it.each([
  "status=wrong&account_id=x&category=bogus&start=2025-02-29&end=1900-01-01",
  "search=" + "x".repeat(101),
  "start=2025-03-02&end=2025-03-01",
  "status=pending&status=posted",
  "search=a%0Ab",
])("drops unusable filters %s", (query) => {
  expect(transactionUrl(readFilters(new URLSearchParams(query)))).toBe(
    "/transactions",
  );
});

it("reads only demo rows, preserving exact amounts, cursor and null merchant", async () => {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async () =>
    Response.json({
      items: [
        {
          id: "a",
          account_id: "b",
          posted_on: "2025-12-31",
          merchant: null,
          amount: "-9007199254740993.25",
          currency: "USD",
          status: "pending",
          provider_category: null,
          category_override: null,
          exclusion: { kind: "pending", counterpart_account_id: null },
        },
      ],
      next_cursor: "next",
    }),
  );
  vi.stubGlobal("fetch", fetch);
  const filters = readFilters(
    new URLSearchParams("end=2026-01-01&category=uncategorized"),
  );
  expect(await loadTransactions({ filters, cursor: "a+b=" })).toMatchObject({
    ok: true,
    page: {
      nextCursor: "next",
      items: [
        {
          merchant: null,
          accountId: "b",
          date: "2025-12-31",
          amount: "-9007199254740993.25",
          exclusion: { kind: "pending", counterpartAccountId: null },
        },
      ],
    },
  });
  const [request] = fetch.mock.calls[0];
  const url = new URL(request.url);
  expect(url.pathname).toBe("/v1/demo/transactions");
  expect(Object.fromEntries(url.searchParams)).toEqual({
    end: "2026-01-01",
    category: "uncategorized",
    cursor: "a+b=",
  });
  expect(request.cache).toBe("no-store");
});

it("knows the owner's own categories by their ID", () => {
  const id = "00000000-0000-0000-0000-00000000000a";
  const all = withOwn([{ id, name: "Pets", counts_as: "income" }]);
  expect(all).toHaveLength(categories.length + 1);
  expect(all.at(-1)).toEqual({
    id,
    label: "Pets",
    spending: false,
    own: "income",
  });
  expect(readCategory(id)).toBe(id);
  expect(readCategory("dining")).toBe("dining");
  expect(readCategory("pets")).toBeNull();
  // The demo has none, so its addresses can't name one.
  const filters = readFilters(new URLSearchParams({ category: id }));
  expect(filters.categoryId).toBe("");
  expect(filterQuery({ ...filters, categoryId: id }).category).toBe(id);
  expect(
    filterQuery({ ...filters, categoryId: "pets" }).category,
  ).toBeUndefined();
});
