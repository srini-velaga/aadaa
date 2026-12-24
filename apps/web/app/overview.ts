"use server";

import { createApiClient } from "@finance/api-client";

async function read<T>(
  get: (
    api: ReturnType<typeof createApiClient>,
    options: { cache: "no-store"; signal: AbortSignal },
  ) => Promise<{ data?: T; response: Response }>,
) {
  try {
    const api = createApiClient(
      process.env.API_BASE_URL ?? "http://127.0.0.1:8000",
    );
    const { data, response } = await get(api, {
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    return response.ok ? (data ?? null) : null;
  } catch {
    return null;
  }
}

export async function loadOverview() {
  return read((api, options) => api.GET("/v1/demo/overview", options));
}

export async function loadCashFlow() {
  return read((api, options) => api.GET("/v1/demo/cash-flow", options));
}
