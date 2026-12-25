import type { components } from "@finance/api-client";

type CashFlow = components["schemas"]["CashFlow"];

/** Null means that something could not be loaded. */
export interface SpendingSource {
  loadCashFlow: () => Promise<CashFlow | null>;
  loadMonth: (period: string) => Promise<CashFlow | null>;
}

/** Only the first answer tells which month is the latest. */
export async function loadLatestMonth(
  { loadMonth }: SpendingSource,
  flow: Promise<CashFlow | null>,
): Promise<CashFlow | null> {
  try {
    // A promise from the server has a then() without an answer, so it can't be chained.
    const latest = (await flow)?.months.at(-1);
    return latest ? await loadMonth(latest.period) : null;
  } catch {
    return null;
  }
}

export function loadSpending(source: SpendingSource) {
  const flow = source.loadCashFlow().catch(() => null);
  return { flow, month: loadLatestMonth(source, flow) };
}

export type SpendingRequests = ReturnType<typeof loadSpending>;
