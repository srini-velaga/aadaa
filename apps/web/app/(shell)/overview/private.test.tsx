import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import OverviewLayout from "./layout";
import Overview from "./page";
import { privateSource } from "./private";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function source(answer: () => Promise<{ data?: unknown; response: Response }>) {
  const GET = vi.fn(answer);
  const options = { headers: { Authorization: "Bearer synthetic" } };
  const session = {
    call: (send: (...args: unknown[]) => unknown) => send({ GET }, options),
  } as unknown as Session;
  return { GET, options, ...privateSource(session) };
}

it("reads the signed-in owner's reports, never the demo ones", async () => {
  const data = [{ id: "a", name: "Reserve", kind: "savings" }];
  const { GET, options, loadOverview, loadCashFlow, loadAccounts } = source(
    async () => ({ data, response: new Response() }),
  );
  const range = { start: "2025-12-01", interval: "day" } as const;
  expect(await loadOverview(range)).toBe(data);
  expect(await loadCashFlow({ start: "2025-12" })).toBe(data);
  expect(await loadAccounts()).toBe(data);
  expect(GET.mock.calls).toEqual([
    ["/v1/overview", { ...options, params: { query: range } }],
    ["/v1/cash-flow", { ...options, params: { query: { start: "2025-12" } } }],
    ["/v1/accounts", options],
  ]);
});

it("asks for the six newest posted transactions", async () => {
  const data = {
    items: [],
    next_cursor: null,
    unsaved: [{ account_id: "a", count: 2 }],
  };
  const { GET, options, loadLatest } = source(async () => ({
    data,
    response: new Response(),
  }));
  expect(await loadLatest()).toEqual({
    items: [],
    nextCursor: null,
    coverageGaps: [{ accountId: "a", count: 2 }],
  });
  expect(GET.mock.calls).toEqual([
    [
      "/v1/transactions",
      { ...options, params: { query: { status: "posted", limit: 6 } } },
    ],
  ]);
  const refused = source(async () => ({
    response: new Response(null, { status: 503 }),
  }));
  expect(await refused.loadLatest()).toBeNull();
});

it("reports a refused or lost answer as failed", async () => {
  const refused = source(async () => ({
    data: { net_worth: "1" },
    response: new Response(null, { status: 503 }),
  }));
  expect(await refused.loadOverview()).toBeNull();
  const lost = source(async () => {
    throw new Error("Session changed");
  });
  expect(await lost.loadCashFlow()).toBeNull();
});

it("asks for no sample figures where people sign in", () => {
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const html = renderToStaticMarkup(
    <OverviewLayout>
      <Overview />
    </OverviewLayout>,
  );
  expect(html).toContain("Loading net worth…");
  expect(html).not.toMatch(/\$\d|synthetic|sample/i);
  expect(fetch).not.toHaveBeenCalled();
});
