"use server";
import { createApiClient } from "@finance/api-client";

export async function checkApi() {
  try {
    const api = createApiClient(
      process.env.API_BASE_URL ?? "http://127.0.0.1:8000",
    );
    const { data } = await api.GET("/healthz", {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    return data?.status === "ok";
  } catch {
    return false;
  }
}
