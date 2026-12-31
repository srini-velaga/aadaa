import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import type { InvestmentsSource } from "../../components/investments/source";
import type { Session } from "../../session/session";
import InvestmentsPage from "./page";
import { holdingsNotice, privateSource } from "./private";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function source(answers: Record<string, unknown>) {
  const GET = vi.fn(async (path: string, options: object) => ({
    data: answers[path],
    response: new Response(null, { status: path in answers ? 200 : 503 }),
    options,
  }));
  const options = { headers: { Authorization: "Bearer synthetic" } };
  const session = {
    call: (send: (...args: unknown[]) => unknown) => send({ GET }, options),
  } as unknown as Session;
  return { GET, options, session, ...privateSource(session) };
}

/** The answer about the one account that the page opens on. */
function opened(
  found: Awaited<ReturnType<InvestmentsSource["loadInvestments"]>>,
) {
  if (!found?.start?.id) throw new Error("Expected an account");
  return found.start.holdings;
}

const HOLDINGS = "/v1/accounts/{account_id}/holdings";
const fund = { id: "b", name: "Birch", kind: "investment", archived_at: null };

const bank = {
  institution_name: "Synthetic Harbor Bank",
  state: "active",
} as Parameters<typeof holdingsNotice>[0];

it.each([
  [{ holdings: "waiting" }, /on the way.*next update/, false],
  [
    { holdings: "not_shared" },
    /only the account’s value.*Share investments/,
    true,
  ],
  [{ holdings: "unsupported" }, /found no investments/, true],
  [{ holdings: "waiting", last_update_failed: true }, /last one failed/, false],
  [{ holdings: "failed" }, /tries again by itself/, false],
  [{ holdings: "waiting", state: "paused" }, /needs your attention/, true],
] as [Partial<typeof bank>, RegExp, boolean][])(
  "says what to expect of holdings for %j",
  (change, text, atBanks) => {
    expect(holdingsNotice({ ...bank, ...change })).toEqual({
      text: expect.stringMatching(text),
      atBanks,
    });
  },
);

it("says nothing about holdings that are current or over", () => {
  expect(holdingsNotice({ ...bank, holdings: "updated" })).toBeNull();
  const over = { ...bank, holdings: "not_shared", state: "disconnected" };
  expect(holdingsNotice(over as typeof bank)).toBeNull();
});

it("reads the holdings of the owner's active investment accounts", async () => {
  const { GET, options, loadInvestments } = source({
    "/v1/accounts": [
      { ...fund, id: "a", kind: "checking" },
      fund,
      { ...fund, id: "c", archived_at: "2026-01-01T00:00:00Z" },
    ],
    "/v1/connections": [
      {
        ...bank,
        holdings: "waiting",
        accounts: [{ account_id: "b" }],
        possible_copies: [{ kind: "checking", may_be: ["a"] }],
      },
    ],
    [HOLDINGS]: { account_id: "b", holdings: null },
  });
  const found = await loadInvestments();
  const accounts = found?.accounts;
  expect(await found?.notice).toBeNull();
  expect(accounts).toMatchObject([{ id: "b", name: "Birch" }]);
  expect(await accounts?.[0].notice).toMatchObject({
    text: expect.stringContaining("on the way"),
  });
  expect(await opened(found)).toEqual({ account_id: "b", holdings: null });
  expect(GET.mock.calls).toEqual([
    ["/v1/accounts", options],
    ["/v1/connections", options],
    [HOLDINGS, { ...options, params: { path: { account_id: "b" } } }],
  ]);
});

it.each([
  [[{ kind: "investment", may_be: ["gone"] }], /^1 account is left out/],
  [
    [
      { kind: "checking", may_be: ["b"] },
      { kind: "investment", may_be: ["b"] },
    ],
    /^2 accounts are left out/,
  ],
])("says that a possible copy is left out", async (possible_copies, text) => {
  const { loadInvestments } = source({
    "/v1/accounts": [fund],
    "/v1/connections": [{ ...bank, accounts: [], possible_copies }],
  });
  expect(await (await loadInvestments())?.notice).toEqual({
    text: expect.stringMatching(text),
    atBanks: true,
  });
});

it("keeps an account whose holdings could not be loaded", async () => {
  const { loadInvestments } = source({ "/v1/accounts": [fund] });
  const found = await loadInvestments();
  const accounts = found?.accounts;
  // Without the banks nobody knows whether something is left out.
  expect((await found?.notice)?.text).toMatch(/could not be checked/);
  expect(accounts).toMatchObject([{ id: "b" }]);
  expect(await accounts?.[0].notice).toBeNull();
  expect(await opened(found)).toBeNull();
  expect(await source({}).loadInvestments()).toBeNull();
});

it("shows holdings before the banks have answered", async () => {
  const s = source({ "/v1/accounts": [fund], [HOLDINGS]: { account_id: "b" } });
  const answer = s.GET.getMockImplementation()!;
  s.GET.mockImplementation((path, options) =>
    path === "/v1/connections" ? new Promise(() => {}) : answer(path, options),
  );
  expect(await opened(await s.loadInvestments())).toEqual({ account_id: "b" });
});

it("opens all accounts together, or the one that was asked for", async () => {
  const other = { ...fund, id: "c", name: "Cedar" };
  const answers = {
    "/v1/accounts": [fund, other, { ...fund, id: "a", archived_at: "2026" }],
    "/v1/connections": [],
    "/v1/portfolio": { value: "33000.00" },
    [HOLDINGS]: { account_id: "c" },
  };
  const all = source(answers);
  const found = await all.loadInvestments();
  expect(found?.accounts.map(({ id }) => id)).toEqual(["b", "c"]);
  expect(found?.start?.id).toBeNull();
  // The accounts are read once they are opened.
  expect(all.GET.mock.calls.map(([path]) => path)).toEqual([
    "/v1/accounts",
    "/v1/connections",
    "/v1/portfolio",
  ]);
  const { session, GET } = source(answers);
  expect(
    await opened(await privateSource(session, "c").loadInvestments()),
  ).toEqual({ account_id: "c" });
  expect(GET.mock.calls.map(([path]) => path)).not.toContain("/v1/portfolio");
  // An archived account, or one of someone else, is not among them.
  for (const asked of ["a", "x"])
    expect(
      (await privateSource(session, asked).loadInvestments())?.start?.id,
    ).toBeNull();
});

it("asks for no sample holdings where people sign in", async () => {
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const html = renderToStaticMarkup(
    await InvestmentsPage({ searchParams: Promise.resolve({}) }),
  );
  expect(html).toContain("Checking your session…");
  expect(html).not.toMatch(/\$\d/);
  expect(fetch).not.toHaveBeenCalled();
});
