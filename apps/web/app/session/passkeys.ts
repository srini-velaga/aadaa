import type { Passkey } from "../components/auth/auth.types";
import { codeRefusal, confirmWithCode } from "./new-code";
import type { Outcome, Session } from "./session";

const TRY_AGAIN = "This is not available right now. Try again in a moment.";

/** Set once someone has a passkey here or does not want one, so that we ask once. */
const ASKED_KEY = "aadaa-passkey-asked";

export const wasAsked = () => window.localStorage.getItem(ASKED_KEY) !== null;
export const doNotAsk = () => window.localStorage.setItem(ASKED_KEY, "yes");

/** The passkeys at Supabase, and which of them our API lets in. See ADR 0036. */
export async function listPasskeys(
  session: Session,
): Promise<Outcome<Passkey[]>> {
  const kept = await session.passkeys.list();
  if (kept.problem !== undefined) return kept;
  // Our API would refuse someone without access yet, and end their first sign-in.
  if (!kept.value.length && session.hasJustSetUp()) return { value: [] };
  try {
    const { data } = await session.call((api, options) =>
      api.GET("/v1/me/passkeys", options),
    );
    if (!data) throw new Error("Not available");
    const allowed = new Set(data.map(({ id }) => id));
    return {
      value: kept.value.map((item) => ({
        ...item,
        allowed: allowed.has(item.id),
      })),
    };
  } catch {
    return { problem: TRY_AGAIN };
  }
}

/** Enters the code that allows one new passkey within the next five minutes. */
export const allowOne = (session: Session, code: string) =>
  confirmWithCode(session, { action: "add_passkey" }, code);

/**
 * Makes a passkey on this device and lets it in. After a refusal by the device the same
 * confirmation still works. One that our API did not accept is removed again.
 */
export async function addPasskey(
  session: Session,
  confirmation: string,
): Promise<Outcome<true> & { needsCode?: boolean }> {
  const made = await session.passkeys.create();
  if (made.problem !== undefined) return made;
  let problem = TRY_AGAIN;
  try {
    const { response, error } = await session.call((api, options) =>
      api.POST("/v1/me/passkeys", {
        ...options,
        body: { passkey_id: made.value, confirmation_id: confirmation },
      }),
    );
    if (response.status === 204) {
      doNotAsk();
      return { value: true };
    }
    if (response.status === 403) problem = codeRefusal(error);
  } catch {
    // It may have been accepted. Removing it is safe either way.
  }
  await session.passkeys.remove(made.value);
  return {
    problem: `${problem} Your device may still show the passkey. You can delete it there.`,
    needsCode: true,
  };
}

/** Ends what the passkey opened first, and then removes it at Supabase. */
export async function removePasskey(
  session: Session,
  id: string,
  code: string,
): Promise<Outcome<true>> {
  const checked = await session.authenticators.check(code);
  if (checked.problem !== undefined) return checked;
  try {
    const { response } = await session.call((api, options) =>
      api.DELETE("/v1/me/passkeys/{passkey_id}", {
        ...options,
        params: { path: { passkey_id: id } },
      }),
    );
    // It was never let in, or an earlier try got this far.
    if (response.status !== 204 && response.status !== 404)
      return { problem: TRY_AGAIN };
  } catch {
    return { problem: TRY_AGAIN };
  }
  const { problem } = await session.passkeys.remove(id);
  return problem === undefined
    ? { value: true }
    : {
        problem:
          "It can't open aadaa any more, but it is still in the list. Try again in a moment.",
      };
}
