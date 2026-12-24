import type { components } from "@finance/api-client";
import { codeRefusal, confirmWithCode } from "../../session/new-code";
import type { Session } from "../../session/session";
import type { PlaidResult } from "./plaid-link";

export type Bank = components["schemas"]["BankConnection"];
export type Terms = components["schemas"]["ConsentTerms"];
/** A finished sign-in, kept in memory until the API has answered. */
type SignIn = components["schemas"]["FinishedLink"];
type OpenPlaid = (linkToken: string) => Promise<PlaidResult>;

/** Nothing changed, and the message says what to do next. */
type Stopped = { state: "stopped"; message: string };

export type Finished =
  | { state: "connected"; bank: Bank }
  /** Only going on with this request links it. Null when that needs a new sign-in. */
  | { state: "duplicate"; existing: string; request: SignIn | null }
  /** No clear answer yet. Sending the same request again is safe. */
  | { state: "unsure"; request: SignIn }
  | Stopped;
export type Connected =
  | Finished
  /** The terms changed, so they must be read again. */
  | { state: "terms" };
export type Repaired =
  | { state: "resumed"; bank: Bank }
  /** Access is over, so the bank must be connected as new. */
  | { state: "ended" }
  | Stopped;
export type Disconnected =
  { state: "disconnected"; bank: Bank } | { state: "refused"; problem: string };

// A bank can take a minute to answer the API, and a request here ends after ten seconds.
const WAITS_MS = [2_000, 5_000, 10_000, 15_000, 15_000];
// So that a clock which is a little off does not hide an update that is due.
const CLOCK_MS = 60_000;

const UNREACHABLE = "The bank service could not be reached. Try again.";
const USED_UP = "That sign-in can’t be used any more. Start again.";

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Whether the API plans to read this bank now, or never has. */
export function isUpdating(bank: Bank, now: number) {
  if (bank.state !== "active") return false;
  const due =
    bank.next_attempt_at !== null &&
    Date.parse(bank.next_attempt_at) <= now + CLOCK_MS;
  return due || (bank.last_success_at === null && !bank.last_update_failed);
}

function whyPlaidStopped(
  result: Exclude<PlaidResult, { state: "finished" }>,
  unchanged: string,
): Stopped {
  let message: string;
  if (result.state === "closed")
    message = result.outside
      ? `You came back before your bank had finished. ${unchanged} If your bank’s page did not open, allow pop-ups for aadaa, or open aadaa in Safari or Chrome instead of inside another app.`
      : `You closed the sign-in. ${unchanged}`;
  else if (result.reason === "load")
    message = `Plaid could not open. ${unchanged} Check your connection and any content blocker, then try again.`;
  else if (result.reason === "outage")
    message = `Your bank or Plaid has a problem right now. ${unchanged} Try again later.`;
  else if (result.reason === "expired")
    message = `The sign-in expired. ${unchanged} Start again.`;
  else
    message = `The bank sign-in did not finish. ${unchanged} Check your details with the bank, then try again.`;
  return { state: "stopped", message };
}

/** Connecting, repairing and disconnecting banks. The rules are in ADR 0021 and 0022. */
export function bankSource(session: Session) {
  const ownerSession = session.getSnapshot().sessionId;
  // A bank sign-in takes minutes, and must never end up with whoever signed in since.
  function checkSession() {
    if (!ownerSession || ownerSession !== session.getSnapshot().sessionId)
      throw new DOMException("Session changed", "AbortError");
  }

  /** Null when there was no answer at all. */
  async function ask<T extends { response: Response }>(
    send: Parameters<typeof session.call<T>>[0],
  ): Promise<T | null> {
    checkSession();
    const result = await session.call(send).catch(() => null);
    checkSession();
    return result;
  }

  async function list(): Promise<Bank[] | null> {
    const result = await ask((api, options) =>
      api.GET("/v1/connections", options),
    );
    return result?.data ?? null;
  }

  const at = (connection_id: string) => ({
    params: { path: { connection_id } },
  });

  async function finish(request: SignIn): Promise<Finished> {
    for (const wait of [...WAITS_MS, null]) {
      const result = await ask((api, options) =>
        api.POST("/v1/connections", { ...options, body: request }),
      );
      if (result?.data) return { state: "connected", bank: result.data };
      const status = result?.response.status;
      if (status === 409) {
        const { connection_id, start_again } = (result?.error ?? {}) as Partial<
          components["schemas"]["LinkRefused"]
        >;
        if (connection_id)
          return {
            state: "duplicate",
            existing: connection_id,
            request: start_again ? null : { ...request, link_duplicate: true },
          };
        if (start_again) return { state: "stopped", message: USED_UP };
        // Another copy of this request is still at work.
      } else if (status === 422)
        return {
          state: "stopped",
          message:
            "The bank sign-in expired. Nothing was connected. Start again.",
        };
      else if (status && status < 500)
        return { state: "stopped", message: USED_UP };
      if (wait !== null) await pause(wait);
    }
    return { state: "unsure", request };
  }

  async function connect(
    consent_version: string,
    link_duplicate: boolean,
    openPlaid: OpenPlaid,
  ): Promise<Connected> {
    const started = await ask((api, options) =>
      api.POST("/v1/connections/link-token", {
        ...options,
        body: { consent_version },
      }),
    );
    if (started?.response.status === 422) return { state: "terms" };
    if (!started?.data)
      return {
        state: "stopped",
        message:
          "Connecting a bank is not available right now. Nothing was connected. Try again later.",
      };
    const signIn = await openPlaid(started.data.link_token);
    checkSession();
    const unchanged = "Nothing was connected.";
    if (signIn.state !== "finished") return whyPlaidStopped(signIn, unchanged);
    const { publicToken, institutionId, accounts } = signIn;
    if (!publicToken || !institutionId)
      return whyPlaidStopped({ state: "failed", reason: "refused" }, unchanged);
    return finish({
      consent_id: started.data.consent_id,
      public_token: publicToken,
      institution_id: institutionId,
      // The API needs one, and treats what is missing as a possible duplicate.
      accounts: accounts.length ? accounts : [{ name: null, mask: null }],
      link_duplicate,
    });
  }

  function resume(id: string) {
    return ask((api, options) =>
      api.POST("/v1/connections/{connection_id}/resume", {
        ...options,
        ...at(id),
      }),
    );
  }

  return {
    list,
    finish,
    connect,

    async terms(): Promise<Terms | null> {
      const result = await ask((api, options) =>
        api.GET("/v1/connections/consent", options),
      );
      return result?.data ?? null;
    },

    /**
     * Updates the same connection again. The bank decides whether that needs a new
     * sign-in, because an earlier one may have worked without us hearing of it.
     */
    async repair(id: string, openPlaid: OpenPlaid): Promise<Repaired> {
      const first = await resume(id);
      if (first?.data) return { state: "resumed", bank: first.data };
      if (first?.response.status !== 409)
        return { state: "stopped", message: UNREACHABLE };
      const link = await ask((api, options) =>
        api.POST("/v1/connections/{connection_id}/link-token", {
          ...options,
          ...at(id),
        }),
      );
      if (link?.response.status === 409) return { state: "ended" };
      if (!link?.data) return { state: "stopped", message: UNREACHABLE };
      const signIn = await openPlaid(link.data.link_token);
      checkSession();
      if (signIn.state !== "finished")
        return whyPlaidStopped(signIn, "Nothing changed.");
      const second = await resume(id);
      if (second?.data) return { state: "resumed", bank: second.data };
      return {
        state: "stopped",
        message:
          second?.response.status === 409
            ? "Your bank still asks for a new sign-in. Wait a few minutes, then try again."
            : "You signed in, but updates did not start yet. Try again. You may not have to sign in a second time.",
      };
    },

    async disconnect(id: string, code: string): Promise<Disconnected> {
      checkSession();
      const { value: confirmation_id, problem } = await confirmWithCode(
        session,
        { action: "disconnect", connection_id: id },
        code,
      );
      checkSession();
      if (problem !== undefined) return { state: "refused", problem };
      const result = await ask((api, options) =>
        api.DELETE("/v1/connections/{connection_id}", {
          ...options,
          params: { path: { connection_id: id }, query: { confirmation_id } },
        }),
      );
      if (result?.data) return { state: "disconnected", bank: result.data };
      if (result?.response.status === 403)
        return { state: "refused", problem: codeRefusal(result.error) };
      // The answer was lost, so look what became of it.
      const now = (await list())?.find((bank) => bank.id === id);
      if (now?.withdrawn_at) return { state: "disconnected", bank: now };
      return {
        state: "refused",
        problem: now
          ? "We could not confirm this, and the bank is still connected. Try again with the next code that your app shows."
          : "We could not confirm this. The bank may be disconnected already. Reload the page to check.",
      };
    },
  };
}

export type BankSource = ReturnType<typeof bankSource>;
