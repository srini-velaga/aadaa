import type { Result } from "../../components/planning/use-changes";
import type { Session } from "../../session/session";

export const UNCONFIRMED =
  "We could not confirm that this was saved. Try it again to be sure.";

/**
 * Requests whose every change answers with the whole list. Nothing is sent after a
 * sign-out, and an answer that did not arrive is never taken for a refusal.
 */
export function listRequests<List>(
  session: Session,
  texts: { missing: string; reasons: Record<string, string> },
) {
  type Answer = { data?: List; error?: unknown; response: Response };
  type Call = Parameters<typeof session.call<Answer>>[0];
  const owner = session.getSnapshot().sessionId;
  const current = () => owner && owner === session.getSnapshot().sessionId;

  function reason(status: number, error: unknown) {
    if (status === 404) return texts.missing;
    const detail =
      error && typeof error === "object" && "detail" in error && error.detail;
    return (
      (typeof detail === "string" && texts.reasons[detail]) ||
      "This was not saved. Try again in a moment."
    );
  }

  return {
    async load(call: Call): Promise<List | "none" | null> {
      if (!current()) return null;
      try {
        const { data, response } = await session.call(call);
        if (response.ok && data) return data;
        if (response.status === 404) return "none";
      } catch {
        // The same as an answer that did not arrive.
      }
      return null;
    },

    async change(call: Call): Promise<Result<List>> {
      if (!current()) return { ok: false, error: UNCONFIRMED };
      try {
        const { data, error, response } = await session.call(call);
        if (response.ok && data) return { ok: true, list: data };
        if (response.status < 500)
          return { ok: false, error: reason(response.status, error) };
      } catch {
        // The same as an answer that did not arrive.
      }
      return { ok: false, error: UNCONFIRMED };
    },
  };
}
