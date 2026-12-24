import type { ChartCoverage } from "../charts/charts.types";

export interface Position {
  id: string;
  name: string;
  currency: string;
  quantity: string;
  price: string | null;
  priceAsOf: string | null;
  value: string | null;
}

export interface InvestmentsData {
  currency: string;
  accountValue: string | null;
  accountAsOf: string | null;
  holdingsAsOf: string;
  cash: string | null;
  positions: readonly Position[];
  coverage?: ChartCoverage;
}

export type InvestmentsProps =
  | { state: "loading" | "empty" | "failed" }
  | { state: "ready"; data: InvestmentsData };
