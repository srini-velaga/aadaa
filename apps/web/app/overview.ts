"use server";

import {
  monthRange,
  type CashFlowRange,
  type OverviewRange,
} from "./components/overview/period";
import { read } from "./read";

export async function loadOverview(range?: OverviewRange) {
  return read((api, options) =>
    api.GET("/v1/demo/overview", { ...options, params: { query: range } }),
  );
}

/** One month and its categories. */
export async function loadMonth(period: string) {
  return read((api, options) =>
    api.GET("/v1/demo/cash-flow", {
      ...options,
      params: { query: monthRange(period) },
    }),
  );
}

export async function loadCashFlow(range?: CashFlowRange) {
  return read((api, options) =>
    api.GET("/v1/demo/cash-flow", { ...options, params: { query: range } }),
  );
}
