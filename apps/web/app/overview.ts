"use server";
import { together } from "./components/overview/payments";

import type { components } from "@finance/api-client";

import {
  monthRange,
  type CashFlowRange,
  type OverviewRange,
} from "./components/overview/period";
import { read } from "./read";

export async function loadBreakdown(
  interval: components["schemas"]["Interval"],
) {
  return read((api, options) =>
    api.GET("/v1/demo/cash-flow/breakdown", {
      ...options,
      params: { query: { interval } },
    }),
  );
}

export async function loadPace() {
  return read((api, options) => api.GET("/v1/demo/cash-flow/pace", options));
}

export async function loadVendors(period: string, category: string) {
  return read((api, options) =>
    api.GET("/v1/demo/cash-flow/vendors", {
      ...options,
      params: { query: { period, category } },
    }),
  );
}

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

export async function loadAlerts() {
  return read((api, options) => api.GET("/v1/demo/alerts", options));
}

export async function loadRecurring() {
  return read((api, options) =>
    api.GET("/v1/demo/recurring-payments", options),
  );
}
export async function loadAheadMonth(month: string) {
  return read((api, options) =>
    api.GET("/v1/demo/looking-ahead/months/{month}", {
      ...options,
      params: { path: { month } },
    }),
  );
}
export async function loadAhead() {
  return together(
    read((api, options) => api.GET("/v1/demo/looking-ahead", options)),
    loadRecurring(),
  );
}
