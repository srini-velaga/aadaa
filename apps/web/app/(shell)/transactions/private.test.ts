import { describe, expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { privateSource } from "./private";
import { readFilters } from "./filters";

const row = {
  id: "a",
  account_id: "b",
  posted_on: "2025-12-31",
  merchant: "Synthetic shop",
  amount: "-9007199254740993.25",
  currency: "USD",
  status: "posted",
  provider_category: "shopping",
  category_override: "dining",
  exclusion: null,
};

function source(response: Response, data?: unknown) {
  const send = vi.fn(async () => ({ data, response }));
  const api = { GET: send, PUT: send };
  const options = { headers: { Authorization: "Bearer synthetic" } };
  const session = {
    call: (request: (...args: unknown[]) => unknown) => request(api, options),
  } as unknown as Session;
  return { send, ...privateSource(session) };
}

it("reads the signed-in list, never the demo one", async () => {
  const { send, loadPage } = source(new Response(), {
    items: [row],
    next_cursor: null,
  });
  const filters = readFilters(new URLSearchParams("search=shop"));
  expect(await loadPage({ filters, cursor: "next" })).toMatchObject({
    ok: true,
    page: {
      items: [{ amount: "-9007199254740993.25", categoryOverride: "dining" }],
    },
  });
  expect(send).toHaveBeenCalledWith("/v1/transactions", {
    headers: { Authorization: "Bearer synthetic" },
    params: {
      query: expect.objectContaining({ search: "shop", cursor: "next" }),
    },
  });
});

it("reads the owner's months, and one month up to the next", async () => {
  const { send, loadCashFlow, loadMonth } = source(new Response(), { a: 1 });
  expect(await loadCashFlow()).toEqual({ a: 1 });
  expect(await loadMonth("2025-12")).toEqual({ a: 1 });
  const headers = { Authorization: "Bearer synthetic" };
  expect(send.mock.calls).toEqual([
    ["/v1/cash-flow", { headers }],
    [
      "/v1/cash-flow",
      { headers, params: { query: { start: "2025-12", end: "2026-01" } } },
    ],
  ]);
  const refused = source(new Response(null, { status: 503 }), { a: 1 });
  expect(await refused.loadMonth("2025-12")).toBeNull();
});

it("passes on which accounts have transactions that were not saved", async () => {
  const filters = readFilters(new URLSearchParams());
  const read = async (page: object) =>
    source(new Response(), { items: [], next_cursor: null, ...page }).loadPage({
      filters,
      cursor: null,
    });
  expect(
    await read({
      unsaved: [
        { account_id: "a", count: 2 },
        { account_id: null, count: 1 },
      ],
    }),
  ).toMatchObject({
    page: {
      coverageGaps: [
        { accountId: "a", count: 2 },
        { accountId: null, count: 1 },
      ],
    },
  });
  // The demo's answer has no such list.
  expect(await read({})).toMatchObject({ page: { coverageGaps: [] } });
});

it.each(["dining", null])("saves the category %s", async (category) => {
  const { send, updateCategory } = source(new Response(), row);
  expect(
    await updateCategory({ transactionId: "a", categoryOverride: category }),
  ).toEqual({ ok: true });
  expect(send).toHaveBeenCalledWith(
    "/v1/transactions/{transaction_id}/category",
    expect.objectContaining({
      params: { path: { transaction_id: "a" } },
      body: { category },
    }),
  );
});

it("explains a save that did not happen", async () => {
  const gone = source(new Response(null, { status: 404 }));
  const change = { transactionId: "a", categoryOverride: "dining" };
  expect(await gone.updateCategory(change)).toMatchObject({
    ok: false,
    error: expect.stringContaining("Reload"),
  });
  const down = source(new Response(null, { status: 503 }));
  expect(await down.updateCategory(change)).toMatchObject({ ok: false });
  expect(
    await down.updateCategory({
      ...change,
      categoryOverride: "not-a-category",
    }),
  ).toMatchObject({ ok: false });
});

it.each([
  [true, { kind: "left_out_by_owner", counterpart_account_id: null }],
  // The rules can still leave it out once it is brought back.
  [false, { kind: "pending", counterpart_account_id: null }],
  [false, null],
])("saves left out %s and returns the reason", async (leftOut, exclusion) => {
  const { send, updateLeftOut } = source(new Response(), { ...row, exclusion });
  expect(await updateLeftOut({ transactionId: "a", leftOut })).toEqual({
    ok: true,
    exclusion: exclusion && {
      kind: exclusion.kind,
      counterpartAccountId: null,
    },
  });
  expect(send).toHaveBeenCalledWith(
    "/v1/transactions/{transaction_id}/left-out",
    expect.objectContaining({
      headers: { Authorization: "Bearer synthetic" },
      params: { path: { transaction_id: "a" } },
      body: { left_out: leftOut },
    }),
  );
});

it("explains a choice that was not saved", async () => {
  const change = { transactionId: "a", leftOut: true };
  const gone = source(new Response(null, { status: 404 }));
  expect(await gone.updateLeftOut(change)).toMatchObject({
    ok: false,
    error: expect.stringContaining("Reload"),
  });
  const down = source(new Response(null, { status: 503 }));
  expect(await down.updateLeftOut(change)).toEqual({
    ok: false,
    error: "Your choice was not saved. Try again in a moment.",
  });
});

it("separates unavailable accounts from an empty list", async () => {
  const down = source(new Response(null, { status: 503 }));
  expect(await down.loadAccounts()).toBeNull();
  const some = source(new Response(), [
    { id: "b", name: "Checking", kind: "x" },
  ]);
  expect(await some.loadAccounts()).toEqual([{ id: "b", name: "Checking" }]);
});

describe("downloading the list", () => {
  const filters = {
    ...readFilters(new URLSearchParams("search=shop&status=posted")),
    dateTo: "2025-12-31",
  };
  const input = { format: "csv", filters, code: "123456" } as const;

  function downloader(answer: () => Promise<unknown>) {
    const post = vi.fn((path: string) =>
      path === "/v1/me/confirmations"
        ? Promise.resolve({ data: { id: "c" }, response: new Response() })
        : answer(),
    );
    const session = {
      call: (request: (...args: unknown[]) => unknown) =>
        request({ POST: post }, {}),
      authenticators: { check: async () => ({ value: undefined }) },
    } as unknown as Session;
    return { post, download: privateSource(session).download };
  }

  it("sends the filters outside the address", async () => {
    const data = { transactions: 2, content: "synthetic" };
    const { post, download } = downloader(async () => ({
      data,
      response: new Response(),
    }));
    expect(await download(input)).toEqual({ value: data });
    expect(post).toHaveBeenLastCalledWith("/v1/transactions/download", {
      body: {
        account_id: undefined,
        category: undefined,
        start: undefined,
        end: "2026-01-01",
        search: "shop",
        status: "posted",
        confirmation_id: "c",
        format: "csv",
      },
      signal: expect.any(AbortSignal),
    });
  });

  it("gives no file without a whole answer", async () => {
    const refused = async () => ({
      error: { detail: "Enter a new authenticator code for this action" },
      response: new Response(null, { status: 403 }),
    });
    expect((await downloader(refused).download(input)).problem).toContain(
      "used before",
    );
    for (const answer of [
      async () => ({
        error: {},
        response: new Response(null, { status: 503 }),
      }),
      // What reading an answer that was cut off does.
      async () => JSON.parse('{"transactions": 2, "content": "date,am'),
    ])
      expect((await downloader(answer).download(input)).problem).toContain(
        "could not be made",
      );
  });
});
