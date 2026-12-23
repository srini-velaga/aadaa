import { createApiClient } from "@finance/api-client";
import type { AccountBalanceCardProps } from "./components/account-balance-card.types";

export async function loadChecking(): Promise<AccountBalanceCardProps> {
  const unavailable = {
    state: "unavailable",
    accountName: "Demo checking",
    accountType: "checking",
    reason:
      "The local demo could not be reached. Check the API and database setup.",
  } as const;
  try {
    const api = createApiClient(
      process.env.API_BASE_URL ?? "http://127.0.0.1:8000",
    );
    const { data, response } = await api.GET("/v1/demo/checking", {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    if (!response.ok || data === undefined) return unavailable;
    if (data === null) return { state: "empty", title: "No accounts yet" };
    if (data.amount === null || !data.as_of) {
      return {
        state: "unavailable",
        accountName: data.name,
        accountType: "checking",
        lastUpdatedAt: data.as_of ?? undefined,
        reason: "No balance was reported for this account.",
      };
    }
    return {
      state: "populated",
      accountName: data.name,
      accountType: "checking",
      balance: { amount: data.amount, currency: data.currency },
      balanceLabel: "Reported balance",
      lastUpdatedAt: data.as_of,
    };
  } catch {
    return unavailable;
  }
}
