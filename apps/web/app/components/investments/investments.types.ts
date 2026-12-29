import type { components } from "@finance/api-client";

export interface InvestmentsData {
  currency: string;
  accountValue: string | null;
  accountAsOf: string | null;
  holdingsAsOf: string | null;
  cash: string | null;
  positions: readonly components["schemas"]["HeldPosition"][];
}

export type InvestmentsProps =
  | { state: "loading" | "empty" | "failed" }
  | {
      state: "ready";
      name: string;
      data: InvestmentsData;
      /** Whether its dates stand beside the page's title, for an account on its own. */
      beside?: boolean;
      inline?: boolean;
    };
