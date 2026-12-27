import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { loadAccounts } from "./accounts";
import { loadHoldings, loadInvestments } from "./investments";
import {
  loadAhead,
  loadRecurring,
  loadAlerts,
  loadCashFlow,
  loadMonth,
  loadOverview,
} from "./overview";
import * as transactions from "./transactions";
import { loadBreakdown, loadVendors } from "./overview";

const ID = "b0000000-0000-4000-8000-000000000000";
const fetch = vi.fn(async () => Response.json([]));

beforeEach(() => {
  vi.stubGlobal("fetch", fetch);
});

afterEach(() => {
  fetch.mockClear();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it("asks for the holdings of an account ID and of nothing else", async () => {
  for (const id of [
    "",
    "..",
    "../../health",
    `${ID}/..`,
    `${ID}\n`,
    null,
    [ID],
  ])
    expect(await loadHoldings(id as string)).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
  await loadHoldings(ID);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("asks the demo for the selected interval and category", async () => {
  await loadAlerts();
  await loadBreakdown("year");
  await loadVendors("2025", "uncategorized");
  const calls: unknown[][] = fetch.mock.calls;
  expect(calls.map(([request]) => (request as Request).url)).toEqual([
    expect.stringMatching(/\/v1\/demo\/alerts$/),
    expect.stringMatching(/\/v1\/demo\/cash-flow\/breakdown\?interval=year$/),
    expect.stringMatching(
      /\/v1\/demo\/cash-flow\/vendors\?period=2025&category=uncategorized$/,
    ),
  ]);
});

it("asks for no demo data on the private website", async () => {
  const query = {
    filters: { search: "", accountId: "", status: "", from: "", to: "" },
    cursor: null,
  } as unknown as Parameters<typeof transactions.loadTransactions>[0];
  const actions = [
    loadAccounts,
    () => loadHoldings(ID),
    loadInvestments,
    loadOverview,
    loadAlerts,
    () => loadMonth("2025-12"),
    loadCashFlow,
    () => loadBreakdown("month"),
    () => loadVendors("2025", "transport"),
    transactions.loadAccounts,
    () => transactions.loadTransactions(query),
    loadRecurring,
    loadAhead,
  ];
  for (const action of actions) await action();
  expect(fetch).toHaveBeenCalledTimes(actions.length + 1);
  fetch.mockClear();

  vi.stubEnv("SUPABASE_ISSUER", "https://example.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_example");
  for (const action of actions)
    expect([null, false]).toContainEqual(
      await action().then((found) => found && "ok" in found && found.ok),
    );
  expect(fetch).not.toHaveBeenCalled();
});
