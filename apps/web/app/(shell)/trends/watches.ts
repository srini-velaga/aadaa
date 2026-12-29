import type { WatchSource } from "../../components/watching/model";
import { limitReached } from "../../session/limit";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";

const UNCONFIRMED =
  "We could not confirm that this was saved. Try again to be sure.";

/** Reads and changes what the signed-in owner watches. */
export function watchSource(session: Session): WatchSource {
  async function change(
    ask: () => Promise<{ error?: unknown; response: Response }>,
  ) {
    try {
      const { error, response } = await ask();
      if (response.ok) return { ok: true } as const;
      return {
        ok: false,
        error:
          response.status === 404
            ? "You no longer watch this. Close this window to see the list."
            : response.status === 409
              ? "This was saved or changed in the meantime. Close this window to see it as it is now."
              : response.status >= 500
                ? UNCONFIRMED
                : (limitReached(error) ??
                  "This was not saved. Check it and try again."),
      } as const;
    } catch {
      return { ok: false, error: UNCONFIRMED } as const;
    }
  }
  return {
    load: (period) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/watches", { ...options, params: { query: { period } } }),
      ),
    add: (request_id, choice) =>
      change(() =>
        session.call((api, options) =>
          api.POST("/v1/watches", {
            ...options,
            body: { ...choice, request_id },
          }),
        ),
      ),
    change: ({ id, version }, choice) =>
      change(() =>
        session.call((api, options) =>
          api.PUT("/v1/watches/{watch_id}", {
            ...options,
            params: { path: { watch_id: id } },
            body: { ...choice, version },
          }),
        ),
      ),
    remove: (id) =>
      change(() =>
        session.call((api, options) =>
          api.DELETE("/v1/watches/{watch_id}", {
            ...options,
            params: { path: { watch_id: id } },
          }),
        ),
      ),
  };
}
