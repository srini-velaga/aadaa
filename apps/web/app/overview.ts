"use server";

import { read } from "./read";

export async function loadOverview() {
  return read((api, options) => api.GET("/v1/demo/overview", options));
}

export async function loadCashFlow() {
  return read((api, options) => api.GET("/v1/demo/cash-flow", options));
}
