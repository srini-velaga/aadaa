import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { loadAccounts } from "./accounts";
import { loadHoldings, loadInvestments } from "./investments";
import { loadCashFlow, loadMonth, loadOverview } from "./overview";
import * as transactions from "./transactions";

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
    () => loadMonth("2025-12"),
    loadCashFlow,
    transactions.loadAccounts,
    () => transactions.loadTransactions(query),
    transactions.loadLatest,
  ];
  for (const action of actions) await action();
  expect(fetch).toHaveBeenCalledTimes(actions.length);
  fetch.mockClear();

  vi.stubEnv("SUPABASE_ISSUER", "https://example.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_example");
  for (const action of actions)
    expect([null, false]).toContainEqual(
      await action().then((found) => found && "ok" in found && found.ok),
    );
  expect(fetch).not.toHaveBeenCalled();
});
