import type { components } from "@finance/api-client";
import type { ReactNode } from "react";

type Schemas = components["schemas"];

export type PortfolioAccount = Schemas["PortfolioAccount"];

export interface InvestmentsData {
  currency: string;
  /** The reported value of the account, or of all that count together. */
  accountValue: string | null;
  accountAsOf: string | null;
  /** Null when no complete list was ever reported. */
  holdingsAsOf: string | null;
  cash: string | null;
  positions: readonly (Schemas["HeldPosition"] &
    Partial<Pick<Schemas["PortfolioPosition"], "parts">>)[];
  /** Who reported it, for an account on its own. */
  institution?: string | null;
  /** Only for several accounts together. */
  portfolio?: {
    accounts: readonly PortfolioAccount[];
    cash: Schemas["PortfolioCash"]["parts"];
    cashUnavailable: readonly string[];
  };
}

export type InvestmentsProps =
  | { state: "loading" | "empty" | "failed" }
  | {
      state: "ready";
      /** Of the account, or “Portfolio” for all of them. */
      name: string;
      data: InvestmentsData;
      /** Without the scene, below an account's row on Overview. */
      inline?: boolean;
      /** Stands between the scene and the list. */
      between?: ReactNode;
    };
