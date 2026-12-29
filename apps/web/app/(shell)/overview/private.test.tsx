import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import type { Session } from "../../session/session";
import OverviewLayout from "./layout";
import Overview from "./page";
import TrendsPage from "../trends/page";
import { loadYear, privateSource } from "./private";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function source(answer: () => Promise<{ data?: unknown; response: Response }>) {
  const GET = vi.fn(answer);
  const POST = vi.fn(answer);
  const getSnapshot = vi.fn(() => ({ sessionId: "first" }));
  const options = { headers: { Authorization: "Bearer synthetic" } };
  const session = {
    getSnapshot,
    call: (send: (...args: unknown[]) => unknown) =>
      send({ GET, POST }, options),
  } as unknown as Session;
  return { GET, POST, getSnapshot, options, ...privateSource(session) };
}

it("reads breakdowns and vendors through the session", async () => {
  const api = source(async () => ({ data: {}, response: new Response() }));
  await api.loadBreakdown("quarter");
  await api.loadVendors("2025-Q4", "transport");
  expect(api.GET.mock.calls).toEqual([
    [
      "/v1/cash-flow/breakdown",
      { ...api.options, params: { query: { interval: "quarter" } } },
    ],
    [
      "/v1/cash-flow/vendors",
      {
        ...api.options,
        params: { query: { period: "2025-Q4", category: "transport" } },
      },
    ],
  ]);
});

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

it.each([
  ["2026-12-20", [{ start: "2026-01-01" }]],
  // The API ends such a range on its first day, which would hide an older history.
  ["2026-01-01", [{ start: "2026-01-01" }, undefined]],
])("asks for a year that ends with the balance of %s", async (day, ranges) => {
  vi.useFakeTimers({ now: new Date("2026-12-25T12:00:00Z") });
  const loadOverview = vi.fn(async () => ({ day }) as never);
  expect(await loadYear({ loadOverview })).toEqual({ day });
  const asked: unknown[][] = loadOverview.mock.calls;
  expect(asked.map(([range]) => range)).toEqual(ranges);
});

it("loads both parts of Looking ahead or fails the tile", async () => {
  const data = {};
  const { GET, options, loadAhead } = source(async () => ({
    data,
    response: new Response(),
  }));
  expect(await loadAhead()).toEqual({ ahead: data, recurring: data });
  expect(GET.mock.calls).toEqual([
    ["/v1/looking-ahead", options],
    ["/v1/recurring-payments", options],
  ]);
  GET.mockResolvedValueOnce({ response: new Response(null, { status: 503 }) });
  expect(await loadAhead()).toBeNull();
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
  expect(await refused.readAlert!("no")).toBeNull();
  expect(await lost.bringAlertsBack!()).toBeNull();
});

it("asks for no sample figures where people sign in", () => {
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const html = renderToStaticMarkup(
    <OverviewLayout>
      <Overview />
      <TrendsPage />
    </OverviewLayout>,
  );
  expect(html).toContain("Loading net worth…");
  expect(html).toContain("Trends");
  expect(html).toContain("Loading spending…");
  expect(html).not.toMatch(/\$\d|synthetic|sample/i);
  expect(fetch).not.toHaveBeenCalled();
});

it("reads and saves alerts in order, keeping ids out of addresses", async () => {
  const data = { alerts: [] };
  const api = source(async () => ({ data, response: new Response() }));
  expect(await api.loadAlerts()).toBe(data);
  expect(
    await Promise.all([api.readAlert!("a"), api.bringAlertsBack!()]),
  ).toEqual([data, data]);
  expect(api.GET.mock.calls).toEqual([["/v1/alerts", api.options]]);
  expect(api.POST.mock.calls).toEqual([
    ["/v1/alerts/read", { ...api.options, body: { id: "a" }, keepalive: true }],
    ["/v1/alerts/reset", api.options],
  ]);
});

it("does not send a queued reset as a different owner", async () => {
  const api = source(async () => ({
    data: { alerts: [] },
    response: new Response(),
  }));
  const pending = api.bringAlertsBack!();
  api.getSnapshot.mockReturnValue({ sessionId: "another" });
  expect(await pending).toBeNull();
  expect(api.POST).not.toHaveBeenCalled();
});

it("reads details for only the opened account in the original session", async () => {
  const api = source(async () => ({ data: [], response: new Response() }));
  expect(api.GET).not.toHaveBeenCalled();
  await api.loadHistory!("a");
  await api.loadHoldings("a");
  const options = { ...api.options, params: { path: { account_id: "a" } } };
  expect(api.GET.mock.calls).toEqual([
    ["/v1/accounts/{account_id}/balances", options],
    ["/v1/accounts/{account_id}/holdings", options],
  ]);
  api.getSnapshot.mockReturnValue({ sessionId: "another" });
  expect(await api.loadHistory!("a")).toBeNull();
  expect(await api.loadHoldings("a")).toBeNull();
  expect(api.GET).toHaveBeenCalledTimes(2);
});
