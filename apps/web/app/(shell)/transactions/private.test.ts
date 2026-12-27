import { describe, expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import { inTurn, privateSource } from "./private";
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
  rule_category: null,
  exclusion: null,
  transfers: [
    {
      outflow_id: "a",
      inflow_id: "c",
      other: {
        id: "c",
        account_id: "d",
        posted_on: "2026-01-02",
        merchant: null,
        amount: "9007199254740993.25",
        currency: "USD",
      },
      state: "review",
      accepted: null,
    },
  ],
};
const transfers = [
  {
    outflowId: "a",
    inflowId: "c",
    other: {
      id: "c",
      accountId: "d",
      date: "2026-01-02",
      merchant: null,
      amount: "9007199254740993.25",
      currency: "USD",
    },
    state: "review",
    accepted: null,
  },
];

function source(response: Response, data?: unknown) {
  const send = vi.fn(async () => ({ data, response }));
  const api = { GET: send, POST: send, PUT: send };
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
  ).toEqual({
    ok: true,
    change: { exclusion: null, transfers, ruleCategory: null },
    others: [],
  });
  expect(send).toHaveBeenCalledWith(
    "/v1/transactions/{transaction_id}/category",
    expect.objectContaining({
      params: { path: { transaction_id: "a" } },
      body: { category },
    }),
  );
});

it("passes on what else a category changed", async () => {
  const { updateCategory } = source(new Response(), { ...row, others: [row] });
  expect(
    await updateCategory({ transactionId: "a", categoryOverride: null }),
  ).toMatchObject({ others: [{ id: "a", transfers }] });
});

it("saves an answer about a card with the number that was seen", async () => {
  const unlinked_card = {
    payments: 3,
    counted: true,
    linked: false,
    latest: true,
  };
  const { send, answerCard } = source(new Response(), {
    transactions: [{ ...row, unlinked_card }],
  });
  const input = { transactionId: "a", counted: true, payments: 3 };
  expect(await answerCard(input)).toMatchObject({
    ok: true,
    transactions: [{ id: "a", unlinkedCard: unlinked_card }],
  });
  expect(send).toHaveBeenCalledWith(
    "/v1/transactions/{transaction_id}/unlinked-card",
    expect.objectContaining({
      params: { path: { transaction_id: "a" } },
      body: { counted: true, agreed_payments: 3 },
    }),
  );
  for (const [status, outdated] of [
    [404, true],
    [409, true],
    [503, false],
  ] as const) {
    const refused = source(new Response(null, { status }));
    expect(await refused.answerCard(input)).toMatchObject({
      ok: false,
      outdated,
      error: expect.stringContaining("saved"),
    });
  }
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

it.each([true, false, null])("saves the answer %s", async (accepted) => {
  const { send, answerTransfer } = source(new Response(), {
    state: "review",
    transactions: [row],
  });
  const pair = { outflowId: "a", inflowId: "c" };
  expect(await answerTransfer({ ...pair, accepted })).toMatchObject({
    ok: true,
    state: "review",
    transactions: [{ id: "a", categoryOverride: "dining", transfers }],
  });
  expect(send).toHaveBeenCalledWith("/v1/transfers/{outflow_id}/{inflow_id}", {
    headers: { Authorization: "Bearer synthetic" },
    params: { path: { outflow_id: "a", inflow_id: "c" } },
    body: { accepted },
  });
});

it.each([
  [404, "newer version"],
  [409, "One of these two changed"],
  [429, "was not saved"],
])("explains an answer that got a %s", async (status, words) => {
  const { answerTransfer } = source(new Response(null, { status }));
  expect(
    await answerTransfer({ outflowId: "a", inflowId: "c", accepted: true }),
  ).toEqual({ ok: false, error: expect.stringContaining(words) });
});

it("asks what a keyword would change, with the keyword only in the body", async () => {
  const match = { id: "b", merchant: "Zelle to Ada", amount: "-4.00" };
  const answer = {
    keyword: "Zelle to Ada",
    rule_category: null,
    matches: 2,
    changes: 1,
    transactions: [
      { ...match, currency: "USD", posted_on: "2026-07-01", changes: true },
    ],
    parties: 1,
    examples: ["Zelle to Ada"],
  };
  const seen = source(new Response(), answer);
  const input = { transactionId: "a", category: "transfer", keyword: null };
  expect(await seen.previewRule(input)).toEqual({
    ok: true,
    preview: {
      keyword: "Zelle to Ada",
      ruleCategory: null,
      matches: 2,
      changes: 1,
      transactions: [
        { ...match, currency: "USD", date: "2026-07-01", changes: true },
      ],
      parties: 1,
      examples: ["Zelle to Ada"],
    },
  });
  expect(seen.send).toHaveBeenLastCalledWith(
    "/v1/transactions/{transaction_id}/category-rule/preview",
    expect.objectContaining({
      params: { path: { transaction_id: "a" } },
      body: { category: "transfer", keyword: null },
    }),
  );
  for (const [status, text] of [
    [404, "Reload"],
    [422, "does not contain"],
    [503, "could not check"],
  ] as const)
    expect(
      await source(new Response(null, { status })).previewRule(input),
    ).toMatchObject({
      ok: false,
      refused: status !== 503,
      error: expect.stringContaining(text),
    });
});

it("saves a keyword with the number that the person agreed to", async () => {
  const input = { transactionId: "a", category: "dining", keyword: "cafe" };
  const seen = source(new Response(), {
    keyword: "cafe",
    transaction: {
      ...row,
      rule_category: "dining",
      rule_keyword: "cafe",
      others: [{ ...row, id: "b" }],
    },
  });
  for (const agreedChanges of [3, 0, null]) {
    expect(await seen.saveRule({ ...input, agreedChanges })).toMatchObject({
      ok: true,
      transaction: { ruleCategory: "dining", ruleKeyword: "cafe" },
      others: [{ id: "b" }],
    });
    expect(seen.send).toHaveBeenLastCalledWith(
      "/v1/transactions/{transaction_id}/category-rule",
      expect.objectContaining({
        params: { path: { transaction_id: "a" } },
        body: {
          category: "dining",
          keyword: "cafe",
          agreed_changes: agreedChanges,
        },
      }),
    );
  }
  for (const [status, text] of [
    [404, "Reload"],
    [409, "new number"],
    [422, "does not contain"],
    [503, "not saved"],
  ] as const)
    expect(
      await source(new Response(null, { status })).saveRule({
        ...input,
        agreedChanges: 3,
      }),
    ).toMatchObject({ ok: false, error: expect.stringContaining(text) });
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

it("says when an answer is still not confirmed the second time", async () => {
  const { answerTransfer, send } = source(new Response(null, { status: 503 }));
  expect(
    await answerTransfer({ outflowId: "a", inflowId: "c", accepted: true }),
  ).toMatchObject({ ok: false, unconfirmed: true });
  expect(send).toHaveBeenCalledTimes(2);
});

it("sends an answer again before the next one", async () => {
  const saved = { state: "matched", transactions: [] };
  const { answerTransfer, send } = source(new Response(), saved);
  send.mockRejectedValueOnce(new Error("lost"));
  const input = { outflowId: "a", inflowId: "c" };
  const results = await Promise.all(
    [false, true].map((accepted) => answerTransfer({ ...input, accepted })),
  );
  expect(results).toMatchObject([{ ok: true }, { ok: true }]);
  const bodies = [false, false, true].map((accepted) => [
    "/v1/transfers/{outflow_id}/{inflow_id}",
    expect.objectContaining({ body: { accepted } }),
  ]);
  expect(send.mock.calls).toEqual(bodies);
});

it("sends one save at a time, also after one that failed", async () => {
  const started: number[] = [];
  const settle: (() => void)[] = [];
  const save = inTurn()(async (value: number) => {
    started.push(value);
    await new Promise<void>((resolve, reject) =>
      settle.push(value === 1 ? reject : resolve),
    );
    return value;
  });
  const [first, second] = [save(1), save(2)];
  await vi.waitFor(() => expect(started).toEqual([1]));
  settle[0]();
  await expect(first).rejects.toBeUndefined();
  await vi.waitFor(() => expect(started).toEqual([1, 2]));
  settle[1]();
  expect(await second).toBe(2);
});
