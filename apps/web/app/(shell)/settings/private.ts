import type { components } from "@finance/api-client";
import type { Outcome, Session } from "../../session/session";
import { trackDeletion } from "./deletion";

type Action = components["schemas"]["Action"];

export type Deletion =
  | { state: "started" }
  /** Nothing was deleted. */
  | { state: "refused"; problem: string }
  /** No clear answer, so it may have started. */
  | { state: "unsure" };

function refusal(error: unknown) {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  // Offering another code would not help here.
  if (typeof detail === "string" && detail.includes("Sign in again"))
    return "You added this authenticator after you signed in. Sign out, sign in again, then come back here.";
  return "That code came too late or was used before. Enter the next one that your app shows.";
}

/**
 * Exporting and deleting. The API accepts each only with a code that was entered
 * after asking for it, so one submitted code runs all three steps. See ADR 0022.
 */
export function privacySource(session: Session) {
  async function confirm(
    action: Action,
    code: string,
  ): Promise<Outcome<string>> {
    let id: string;
    try {
      const { data } = await session.call((api, options) =>
        api.POST("/v1/me/confirmations", { ...options, body: { action } }),
      );
      if (!data) throw new Error("Not available");
      id = data.id;
    } catch {
      return { problem: "This is not available right now. Try again." };
    }
    const { problem } = await session.authenticators.check(code);
    return problem === undefined ? { value: id } : { problem };
  }

  return {
    async download(code: string): Promise<Outcome<Blob>> {
      const { value: confirmation_id, problem } = await confirm("export", code);
      if (problem !== undefined) return { problem };
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/me/export", {
            ...options,
            body: { confirmation_id },
            parseAs: "blob",
          }),
        );
        if (data) return { value: data };
        if (response.status === 403) return { problem: refusal(error) };
      } catch {
        // The same as an answer without a file.
      }
      return {
        problem:
          "Your file could not be made. Try again with the next code that your app shows.",
      };
    },

    /** Also signs out once the account is closed. */
    async deleteEverything(code: string): Promise<Deletion> {
      const { sessionId } = session.getSnapshot();
      const note = trackDeletion(session);
      const { value: confirmation_id, problem } = await confirm("delete", code);
      if (problem !== undefined) {
        note("refused");
        return { state: "refused", problem };
      }
      note("waiting");
      let status: number | undefined;
      let error: unknown;
      try {
        await session.call(async (api, options) => {
          const answer = await api.DELETE("/v1/me", {
            ...options,
            params: { query: { confirmation_id } },
          });
          // Kept even if the session ends while the answer is on its way.
          status = answer.response.status;
          error = answer.error;
          return answer;
        });
      } catch {
        // The answer was lost, or an earlier request already closed the account.
      }
      if (status === 202) {
        note("started");
        // Someone else may have signed in here since.
        if (session.getSnapshot().sessionId === sessionId)
          void session.signOut();
        return { state: "started" };
      }
      if (status === 403) {
        note("refused");
        return { state: "refused", problem: refusal(error) };
      }
      note("unsure");
      return { state: "unsure" };
    },
  };
}

export type PrivacySource = ReturnType<typeof privacySource>;
