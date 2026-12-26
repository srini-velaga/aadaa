import { createApiClient } from "@finance/api-client";
import { signInConfig } from "./session/config";

/**
 * Asks the API for demo data. Anyone can call the server actions that use this, on the
 * private website too, so there it does nothing.
 */
export async function read<T>(
  get: (
    api: ReturnType<typeof createApiClient>,
    options: { cache: "no-store"; signal: AbortSignal },
  ) => Promise<{ data?: T; response: Response }>,
) {
  if (signInConfig()) return null;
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
