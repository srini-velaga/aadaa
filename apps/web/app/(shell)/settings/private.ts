import { codeRefusal, confirmWithCode } from "../../session/new-code";
import type { Outcome, Session } from "../../session/session";
import { trackDeletion } from "./deletion";

export type Deletion =
  | { state: "started" }
  /** Nothing was deleted. */
  | { state: "refused"; problem: string }
  /** No clear answer, so it may have started. */
  | { state: "unsure" };

/** A ZIP file ends with a record of its contents, so a file that was cut off has none. */
async function isComplete(file: Blob) {
  return (await file.slice(-22, -18).text()) === "PK\x05\x06";
}

/**
 * Exporting and deleting. The API accepts each only with a code that was entered
 * after asking for it, so one submitted code runs all three steps. See ADR 0022.
 */
export function privacySource(session: Session) {
  return {
    async download(code: string): Promise<Outcome<Blob>> {
      const { value: confirmation_id, problem } = await confirmWithCode(
        session,
        { action: "export" },
        code,
      );
      if (problem !== undefined) return { problem };
      try {
        const { data, error, response } = await session.call((api, options) =>
          api.POST("/v1/me/export", {
            ...options,
            body: { confirmation_id },
            parseAs: "blob",
            // A little longer than our server waits, so that its answer arrives.
            signal: AbortSignal.timeout(35_000),
          }),
        );
        if (data && (await isComplete(data))) return { value: data };
        if (response.status === 403) return { problem: codeRefusal(error) };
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
      const { value: confirmation_id, problem } = await confirmWithCode(
        session,
        { action: "delete" },
        code,
      );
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
        return { state: "refused", problem: codeRefusal(error) };
      }
      note("unsure");
      return { state: "unsure" };
    },
  };
}

export type PrivacySource = ReturnType<typeof privacySource>;
