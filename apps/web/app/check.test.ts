import { afterEach, expect, it, vi } from "vitest";
import { checkApi } from "./check";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

// Cloud Run keeps some paths ending in z, so /healthz may never reach the API.
it("asks for the health path that a hosted API can answer", async () => {
  vi.stubEnv("API_BASE_URL", "https://api.example");
  const fetch = vi.fn(async (request: Request) => {
    void request;
    return Response.json({ status: "ok" });
  });
  vi.stubGlobal("fetch", fetch);
  expect(await checkApi()).toBe(true);
  expect(fetch.mock.calls[0]?.[0].url).toBe("https://api.example/health");
});
