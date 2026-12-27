/**
 * Exact decimal string such as "4285.50", or null when the value is unknown.
 * Null is never the same as "0".
 */
export type ChartAmount = string | null;

export interface ChartCoverage {
  /** How many sources the figures include, for example 3 of 4 accounts. */
  included: number;
  total: number;
  /** Plural noun for the sources, for example "accounts". */
  unit: string;
  /** Plain statements about what was left out. */
  notes?: readonly string[];
}

interface ChartDataShared {
  /** ISO 4217 code. Every amount in one chart shares this currency. */
  currency: string;
  /** ISO instant the figures were read. */
  asOf?: string;
  coverage?: ChartCoverage;
}

export interface NetWorthPoint {
  /** YYYY-MM-DD for daily data, YYYY-MM for monthly data. */
  period: string;
  amount: ChartAmount;
  /**
   * True when the amount leaves out an account, or includes one with transactions
   * that could not be saved. False when it is complete. When omitted, the chart's
   * own coverage decides.
   */
  partial?: boolean;
  /** True when a balance in it is worked out from transactions. */
  estimated?: boolean;
}

export interface NetWorthData extends ChartDataShared {
  /**
   * Spacing of the points. Periods absent between the first and last become
   * gaps. Send unknown periods at either end of the range as null.
   */
  interval: "day" | "month";
  points: readonly NetWorthPoint[];
}

export interface CashFlowMonth {
  /** YYYY-MM */
  period: string;
  income: ChartAmount;
  /** Positive amount spent. Negative when refunds exceed purchases. */
  spending: ChartAmount;
  /** Supplied by the API. The chart never derives it. */
  net: ChartAmount;
  partial?: boolean;
}

export interface CashFlowData extends ChartDataShared {
  /** Send unknown months at either end of the range as null. */
  months: readonly CashFlowMonth[];
  /** The period of a month that is not over, so that nobody compares it with a full one. */
  unfinished?: string | null;
}

export type ChartState<Data> =
  | { state: "loading" }
  | { state: "empty"; message?: string }
  | { state: "failed"; message?: string; onRetry?: () => void }
  | { state: "ready"; data: Data };

export interface ChartDisplayProps {
  title?: string;
  /** Selected range or period, for example "January to December 2026". */
  subtitle?: string;
  headingLevel?: "h2" | "h3" | "h4";
  className?: string;
  locale?: string;
}

export type ChartProps<Data> = ChartState<Data> & ChartDisplayProps;
