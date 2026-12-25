import type { components } from "@finance/api-client";

type CashFlow = components["schemas"]["CashFlow"];

/** Null means that something could not be loaded. */
export interface SpendingSource {
  loadCashFlow: () => Promise<CashFlow | null>;
  loadMonth: (period: string) => Promise<CashFlow | null>;
}

/** Only the first answer tells which month is the latest. */
export function loadLatestMonth(
  { loadMonth }: SpendingSource,
  flow: Promise<CashFlow | null>,
): Promise<CashFlow | null> {
  return flow
    .then((report) => {
      const latest = report?.months.at(-1);
      return latest ? loadMonth(latest.period) : null;
    })
    .catch(() => null);
}

export function loadSpending(source: SpendingSource) {
  const flow = source.loadCashFlow().catch(() => null);
  return { flow, month: loadLatestMonth(source, flow) };
}

export type SpendingRequests = ReturnType<typeof loadSpending>;
