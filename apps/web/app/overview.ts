"use server";

import { monthRange } from "./components/overview/period";
import { read } from "./read";

export async function loadOverview() {
  return read((api, options) => api.GET("/v1/demo/overview", options));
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

export async function loadCashFlow() {
  return read((api, options) => api.GET("/v1/demo/cash-flow", options));
}
