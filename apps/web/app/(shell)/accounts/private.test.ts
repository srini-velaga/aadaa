import type { components } from "@finance/api-client";
import { expect, expectTypeOf, it, vi } from "vitest";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { SUPPORTED_CURRENCY_OPTIONS } from "../../components/manual-accounts/manual-accounts.validation";
import type { Session } from "../../session/session";
import { privateSource } from "./private";

const account = {
  id: "a",
  name: "Travel card",
  kind: "credit_card",
  currency: "USD",
  source: "manual",
  archived_at: null,
  institution_name: null,
  unsaved_transactions: 0,
  mask: null,
};
const create = {
  name: account.name,
  classification: "debt",
  accountType: "credit_card",
  currency: "USD",
  openingBalance: { amount: "100", asOfDate: "2025-01-01", currency: "USD" },
} as const;
const balance = {
  accountId: "a",
  currency: "USD",
  amount: "-200",
  asOfDate: "2025-01-02",
  note: "Refund",
};
const entry = {
  amount: null,
  currency: "USD",
  as_of: "2025-01-02",
  note: null,
};
const headers = { Authorization: "Bearer synthetic" };
const ok = (data: unknown) => ({ data, response: new Response() });
const failed = (status: number, error?: unknown) => ({
  error,
  response: new Response(null, { status }),
});

function source() {
  const api = { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn(), PATCH: vi.fn() };
  const snapshot = { sessionId: "first" };
  const session = {
    getSnapshot: () => snapshot,
    call: (send: (...args: unknown[]) => unknown) => send(api, { headers }),
  } as unknown as Session;
  let rows: ManualAccountRecord[] = [];
  const actions = privateSource(session, (change) => {
    rows = change(rows);
  });
  return {
    ...api,
    ...actions,
    snapshot,
    rows: () => rows,
    async load() {
      rows = (await actions.loadAccounts()) ?? [];
    },
  };
}

it("offers every currency accepted by the generated client", () => {
  expectTypeOf<(typeof SUPPORTED_CURRENCY_OPTIONS)[number]>().toEqualTypeOf<
    components["schemas"]["NewAccount"]["currency"]
  >();
});

it("loads histories concurrently, keeps a null latest entry and retries only the failed account", async () => {
  const s = source();
  let finish!: () => void;
  s.GET.mockResolvedValueOnce(
    ok([
      account,
      { ...account, id: "b", source: "linked", unsaved_transactions: 2 },
    ]),
  )
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () =>
            resolve(
              ok([entry, { ...entry, amount: "100", as_of: "2025-01-01" }]),
            );
        }),
    )
    .mockRejectedValueOnce(new Error());
  const reading = s.load();
  await vi.waitFor(() => expect(s.GET).toHaveBeenCalledTimes(3));
  finish();
  await reading;
  expect(s.GET).toHaveBeenNthCalledWith(1, "/v1/accounts", { headers });
  expect(s.rows()).toMatchObject([
    {
      currentBalance: { amount: null },
      classification: "debt",
      historyFailed: false,
    },
    {
      readOnly: true,
      historyFailed: true,
      currentBalance: null,
      unsavedTransactions: 2,
    },
  ]);
  s.GET.mockResolvedValueOnce(ok([]));
  await s.onRetryHistory("b");
  expect(s.GET).toHaveBeenLastCalledWith("/v1/accounts/{account_id}/balances", {
    headers,
    params: { path: { account_id: "b" } },
  });
  expect(s.rows()[1]).toMatchObject({
    currentBalance: null,
    historyFailed: false,
  });
});

it("knows a balance from the list when its history can't be read", async () => {
  const s = source();
  const balance = { amount: "12.50", currency: "USD", as_of: "2025-01-02" };
  s.GET.mockResolvedValueOnce(
    ok([{ ...account, balance }]),
  ).mockRejectedValueOnce(new Error());
  await s.load();
  expect(s.rows()).toMatchObject([
    {
      historyFailed: true,
      currentBalance: { amount: "12.50", asOfDate: "2025-01-02" },
      balanceHistory: [],
    },
  ]);
});

it("keeps a create ID after a lost reply and uses the returned account", async () => {
  const s = source();
  s.POST.mockRejectedValueOnce(new Error("private")).mockResolvedValueOnce(
    ok({ ...account, name: "Saved card" }),
  );
  s.GET.mockResolvedValueOnce(ok([entry]));
  expect(await s.onCreateAccount(create)).toMatchObject({ ok: false });
  expect(await s.onCreateAccount(create)).toMatchObject({ ok: true });
  const body = s.POST.mock.calls[0][1].body;
  expect(body).toEqual({
    name: "Travel card",
    currency: "USD",
    kind: "credit_card",
    request_id: expect.any(String),
    opening_balance: { amount: "100", as_of: "2025-01-01" },
  });
  expect(s.POST).toHaveBeenLastCalledWith("/v1/accounts", { headers, body });
  expect(s.rows()[0].name).toBe("Saved card");
});

it("checks a changed create after a timeout and stops when the first account exists", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(failed(503));
  await s.onCreateAccount(create);
  const id = s.POST.mock.calls[0][1].body.request_id;
  const changed = { ...create, name: "New name" };
  s.GET.mockResolvedValueOnce(failed(503))
    .mockResolvedValueOnce(ok([{ ...account, id }]))
    .mockResolvedValueOnce(ok([]));
  expect(await s.onCreateAccount(changed)).toMatchObject({ ok: false });
  expect(await s.onCreateAccount(changed)).toMatchObject({
    ok: true,
    message: expect.stringContaining("Travel card"),
  });
  expect(s.POST).toHaveBeenCalledTimes(1);
  expect(s.rows()).toHaveLength(1);
});

it("retries an exact balance once and reports a successful write even when history fails", async () => {
  const s = source();
  s.GET.mockResolvedValueOnce(ok([account]))
    .mockResolvedValueOnce(ok([]))
    .mockRejectedValueOnce(new Error());
  await s.load();
  s.POST.mockResolvedValueOnce(failed(500)).mockResolvedValueOnce(ok(entry));
  expect(await s.onRecordBalance(balance)).toMatchObject({ ok: false });
  expect(await s.onRecordBalance(balance)).toMatchObject({
    ok: true,
    message: expect.stringContaining("saved"),
  });
  const { request_id } = s.POST.mock.calls[0][1].body;
  expect(request_id).toBeTruthy();
  expect(s.POST).toHaveBeenLastCalledWith(
    "/v1/accounts/{account_id}/balances",
    {
      headers,
      params: { path: { account_id: "a" } },
      body: {
        amount: "-200",
        currency: "USD",
        as_of: "2025-01-02",
        note: "Refund",
        request_id,
      },
    },
  );
  expect(s.rows()[0].historyFailed).toBe(true);
});

it("maps validation locations without reflecting server messages and explains conflicts", async () => {
  const s = source();
  const problem = (...path: string[]) =>
    failed(422, {
      detail: [{ loc: ["body", ...path], msg: "private", type: "value_error" }],
    });
  s.POST.mockResolvedValueOnce(problem("opening_balance", "amount"))
    .mockResolvedValueOnce(problem("note"))
    .mockResolvedValueOnce(failed(409));
  const result = await s.onCreateAccount(create);
  expect(result).toMatchObject({
    ok: false,
    fieldErrors: { openingBalanceAmount: expect.any(String) },
  });
  expect(JSON.stringify(result)).not.toContain("private");
  expect(await s.onRecordBalance(balance)).toMatchObject({
    ok: false,
    fieldErrors: { note: expect.any(String) },
  });
  expect(
    await s.onRecordBalance({ ...balance, note: "changed" }),
  ).toMatchObject({ ok: false, error: expect.stringContaining("Reload") });
  expect(s.POST.mock.calls[1][1].body.request_id).not.toBe(
    s.POST.mock.calls[2][1].body.request_id,
  );
});

it("says which limit a new account or balance would pass", async () => {
  const s = source();
  const full = { loc: ["body"], msg: "You can add 200", type: "limit_reached" };
  s.POST.mockResolvedValueOnce(failed(422, { detail: [full] }));
  expect(await s.onCreateAccount(create)).toEqual({
    ok: false,
    error: "You can add 200. Nothing was saved.",
  });
});

it("drops a save when the session ends before the answer", async () => {
  const s = source();
  s.POST.mockImplementationOnce(async () => {
    s.snapshot.sessionId = "second";
    throw new Error("Session changed");
  });
  await expect(s.onCreateAccount(create)).rejects.toMatchObject({
    name: "AbortError",
  });
  expect(s.GET).not.toHaveBeenCalled();
  expect(s.rows()).toEqual([]);
});

it("keeps the server's current balance and history through a backdate, rename and archive", async () => {
  const s = source();
  const latest = { ...entry, amount: "-200" };
  const earlier = { ...entry, amount: "100", as_of: "2025-01-01" };
  s.GET.mockResolvedValueOnce(ok([account]))
    .mockResolvedValueOnce(ok([latest]))
    .mockResolvedValueOnce(ok([latest, earlier]));
  await s.load();
  const renamed = { ...account, name: "Travel" };
  const archived_at = "2026-01-02T12:00:00Z";
  s.POST.mockResolvedValueOnce(ok(earlier)).mockResolvedValueOnce(
    ok({ ...renamed, archived_at }),
  );
  s.PATCH.mockResolvedValueOnce(ok(renamed));
  await s.onRecordBalance({
    ...balance,
    amount: "100",
    asOfDate: earlier.as_of,
    note: undefined,
  });
  expect(s.rows()[0].currentBalance?.amount).toBe("-200");
  await s.onRenameAccount({ accountId: "a", name: " Travel " });
  const params = { path: { account_id: "a" } };
  expect(s.PATCH).toHaveBeenCalledWith("/v1/accounts/{account_id}", {
    headers,
    params,
    body: { name: " Travel " },
  });
  expect(s.rows()[0].name).toBe("Travel");
  await s.onArchiveAccount({ accountId: "a" });
  expect(s.POST).toHaveBeenLastCalledWith("/v1/accounts/{account_id}/archive", {
    headers,
    params,
  });
  expect(s.rows()[0]).toMatchObject({
    archivedAt: archived_at,
    balanceHistory: [{ amount: "-200" }, { amount: "100" }],
  });
});

it("allows corrected details after a rejected create without looking for a saved account", async () => {
  const s = source();
  s.POST.mockResolvedValueOnce(failed(422)).mockResolvedValueOnce(ok(account));
  s.GET.mockResolvedValueOnce(failed(503));
  await s.onCreateAccount(create);
  expect(
    await s.onCreateAccount({ ...create, name: "Corrected" }),
  ).toMatchObject({ ok: true, message: expect.stringContaining("Saved") });
  expect(s.GET).toHaveBeenCalledTimes(1);
  expect(s.POST.mock.calls[0][1].body.request_id).not.toBe(
    s.POST.mock.calls[1][1].body.request_id,
  );
  expect(s.rows()[0]).toMatchObject({
    historyFailed: true,
    currentBalance: null,
  });
});

it("keeps an uncertain create through a rejected change", async () => {
  const s = source();
  s.POST.mockRejectedValueOnce(new Error());
  await s.onCreateAccount(create);
  s.GET.mockResolvedValueOnce(ok([]));
  s.POST.mockResolvedValueOnce(failed(422));
  await s.onCreateAccount({ ...create, name: "Rejected" });
  const [first, second] = s.POST.mock.calls.map(
    ([, { body }]) => body.request_id,
  );
  expect(second).toBe(first);
  s.GET.mockResolvedValueOnce(ok([{ ...account, id: first }]));
  s.GET.mockResolvedValueOnce(ok([]));
  expect(
    await s.onCreateAccount({ ...create, name: "Corrected" }),
  ).toMatchObject({
    message: expect.stringMatching(/earlier save.*different account/),
  });
  expect(s.POST).toHaveBeenCalledTimes(2);
});

it.each([
  ["saved", async () => ok(entry)],
  ["uncertain", () => Promise.reject(new Error())],
])(
  "ignores a slow history retry that overlapped a %s balance",
  async (_, reply) => {
    const s = source();
    s.GET.mockResolvedValueOnce(ok([account])).mockResolvedValueOnce(
      failed(503),
    );
    await s.load();
    const slow = Promise.withResolvers<unknown>();
    s.GET.mockReturnValueOnce(slow.promise as never);
    const retry = s.onRetryHistory(account.id);
    s.POST.mockImplementationOnce(reply);
    s.GET.mockResolvedValue(failed(503));
    await s.onRecordBalance(balance);
    slow.resolve(ok([{ ...entry, amount: "1" }]));
    await retry;
    expect(s.rows()[0]).toMatchObject({
      historyFailed: true,
      currentBalance: null,
    });
    s.GET.mockResolvedValue(ok([entry]));
    await s.onRetryHistory(account.id);
    expect(s.rows()[0].historyFailed).toBe(false);
  },
);

it("loads accounts in name order", async () => {
  const s = source();
  s.GET.mockResolvedValueOnce(
    ok([account, { ...account, id: "z", name: "Checking" }]),
  ).mockResolvedValue(ok([]));
  await s.load();
  expect(s.rows().map((row) => row.name)).toEqual(["Checking", "Travel card"]);
});

it.each([false, true])(
  "points to history after an uncertain balance save with changed details (intervening rejection: %s)",
  async (rejected) => {
    const s = source();
    s.POST.mockRejectedValueOnce(new Error());
    await s.onRecordBalance(balance);
    if (rejected) {
      s.POST.mockResolvedValueOnce(failed(422));
      await s.onRecordBalance({ ...balance, amount: "99" });
    }
    s.POST.mockResolvedValueOnce(ok(entry));
    s.GET.mockResolvedValueOnce(ok([entry]));
    expect(
      await s.onRecordBalance({ ...balance, amount: "100" }),
    ).toMatchObject({
      ok: true,
      message: expect.stringMatching(/earlier.*may.*history/i),
    });
  },
);

it("keeps what is on screen when a history retry fails too", async () => {
  const s = source();
  s.GET.mockResolvedValueOnce(ok([account])).mockResolvedValueOnce(failed(503));
  await s.load();
  const before = s.rows()[0];
  s.GET.mockResolvedValueOnce(failed(503));
  await s.onRetryHistory(account.id);
  expect(s.rows()[0]).toBe(before);
});

it("does not let an older read open an account that was archived since", async () => {
  const s = source();
  const archived = { ...account, archived_at: "2025-01-03T00:00:00Z" };
  s.GET.mockResolvedValue(ok([]));
  s.POST.mockResolvedValueOnce(ok(archived));
  let finish!: () => void;
  s.GET.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(ok([account]));
      }),
  );
  const older = s.loadAccounts();
  await s.onArchiveAccount({ accountId: "a" });
  finish();
  expect(await older).toMatchObject([{ archivedAt: archived.archived_at }]);
  // One that began later knows better, because an answer may have opened it again.
  s.GET.mockResolvedValueOnce(ok([account]));
  expect(await s.loadAccounts()).toMatchObject([{ archivedAt: null }]);

  // The same goes for one that was archived and then restored here.
  s.GET.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(ok([archived]));
      }),
  );
  s.POST.mockResolvedValueOnce(ok(account));
  const old = s.loadAccounts();
  await s.onRestoreAccount!({ accountId: "a" });
  finish();
  expect(await old).toMatchObject([{ archivedAt: null }]);
});

it("uses the server label and preserves the source name after a nickname change", async () => {
  const s = source();
  const bank = {
    ...account,
    source: "provider",
    original_name: account.name,
    nickname: null,
  };
  s.GET.mockResolvedValueOnce(ok([bank])).mockResolvedValueOnce(ok([]));
  await s.load();
  s.PUT.mockResolvedValueOnce(
    ok({ ...bank, name: "Everyday", nickname: "Everyday" }),
  )
    .mockResolvedValueOnce(failed(422))
    .mockResolvedValueOnce(ok(bank));
  await s.onNickname!("a", " Everyday ");
  expect(s.PUT).toHaveBeenCalledWith("/v1/accounts/{account_id}/nickname", {
    headers,
    params: { path: { account_id: "a" } },
    body: { nickname: "Everyday" },
  });
  expect(s.rows()[0]).toMatchObject({
    name: "Everyday",
    originalName: account.name,
    readOnly: true,
  });
  expect((await s.onNickname!("a", "invalid")).ok).toBe(false);
  expect(s.rows()[0].name).toBe("Everyday");
  await s.onNickname!("a", "");
  expect(s.rows()[0].name).toBe(account.name);
});

it.each([
  ["archive", { archived_at: "2026-01-02T12:00:00Z" }],
  ["rename", { original_name: "New" }],
])(
  "keeps a nickname and a later %s through an older read",
  async (_, later) => {
    const s = source();
    const named = {
      ...account,
      original_name: account.name,
      name: "Daily",
      nickname: "Daily",
    };
    const changed = { ...named, ...later };
    let finish!: () => void;
    s.GET.mockResolvedValue(ok([]));
    s.GET.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = () => resolve(ok([account]));
        }),
    );
    s.PUT.mockResolvedValueOnce(ok(named));
    s.POST.mockResolvedValueOnce(ok(changed));
    s.PATCH.mockResolvedValueOnce(ok(changed));
    const older = s.loadAccounts();
    await s.onNickname!("a", "Daily");
    if ("archived_at" in later) await s.onArchiveAccount({ accountId: "a" });
    else await s.onRenameAccount({ accountId: "a", name: "New" });
    finish();
    expect(await older).toMatchObject([
      {
        name: "Daily",
        nickname: "Daily",
        originalName: changed.original_name,
        archivedAt: changed.archived_at,
      },
    ]);
  },
);

it("keeps an account archived when an earlier nickname save answers late", async () => {
  const s = source();
  const named = { ...account, name: "Daily", nickname: "Daily" };
  const archived_at = "2026-01-02T12:00:00Z";
  s.GET.mockResolvedValueOnce(ok([account])).mockResolvedValueOnce(ok([]));
  await s.load();
  let finish!: () => void;
  s.PUT.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(ok(named));
      }),
  );
  s.POST.mockResolvedValueOnce(ok({ ...named, archived_at }));
  const saves = [
    s.onNickname!("a", "Daily"),
    s.onArchiveAccount({ accountId: "a" }),
  ];
  await vi.waitFor(() => expect(s.PUT).toHaveBeenCalled());
  await new Promise((resolve) => setTimeout(resolve));
  finish();
  await Promise.all(saves);
  expect(s.rows()[0]).toMatchObject({ name: "Daily", archivedAt: archived_at });
});
