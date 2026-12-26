import type { components } from "@finance/api-client";
import { limitReached } from "./limit";
import type { Outcome, Session } from "./session";

type Confirmation = components["schemas"]["NewConfirmation"];

/**
 * Asks to confirm an action and enters the code for it. The API accepts only a code
 * that was entered after asking, so one submitted code runs both. See ADR 0022.
 */
export async function confirmWithCode(
  session: Session,
  body: Confirmation,
  code: string,
): Promise<Outcome<string>> {
  let id: string;
  try {
    const { data, error, response } = await session.call((api, options) =>
      api.POST("/v1/me/confirmations", { ...options, body }),
    );
    if (response.status === 403) return { problem: codeRefusal(error) };
    const limit = limitReached(error);
    if (limit) return { problem: limit };
    if (!data) throw new Error("Not available");
    id = data.id;
  } catch {
    return { problem: "This is not available right now. Try again." };
  }
  const { problem } = await session.authenticators.check(code);
  return problem === undefined ? { value: id } : { problem };
}

/** Why the API did not accept the code for an action. */
export function codeRefusal(error: unknown) {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  // Offering another code would not help here.
  if (typeof detail === "string" && detail.includes("Sign in again"))
    return "You added this authenticator after you signed in. Sign out, sign in again, then come back here.";
  return "That code came too late or was used before. Enter the next one that your app shows.";
}
