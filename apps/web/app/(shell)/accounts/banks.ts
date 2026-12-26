import type { components } from "@finance/api-client";
import { codeRefusal, confirmWithCode } from "../../session/new-code";
import type { Session } from "../../session/session";
import { type Bank, type Copy, isOver } from "./bank-state";
import type { PlaidResult } from "./plaid-link";

export type Terms = components["schemas"]["ConsentTerms"];
/** How many banks were ever linked, and how many can be. */
export type Links = components["schemas"]["BankLinks"];
/** A finished sign-in, kept in memory until the API has answered. */
type SignIn = components["schemas"]["FinishedLink"];
type OpenPlaid = (linkToken: string) => Promise<PlaidResult>;

/** Nothing changed, and the message says what to do next. */
type Stopped = {
  state: "stopped";
  message: string;
  /** It was cut off, so it may still go through. */
  late?: boolean;
};

export type Finished =
  | { state: "connected"; bank: Bank }
  /** Only going on with this request links it. Null when that needs a new sign-in. */
  | {
      state: "duplicate";
      existing: string;
      institution: string;
      /** The API's own words, for a connection that the page does not know. */
      detail: string;
      request: SignIn | null;
    }
  /** No clear answer yet. Sending the same request again is safe. */
  | { state: "unsure"; request: SignIn }
  /** Every free link is used. Nothing was connected. */
  | { state: "limit" }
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
export type Shared =
  | { state: "shared"; bank: Bank }
  /** No clear answer yet. Sending the same consent again is safe. */
  | { state: "unsure"; consent: string }
  | { state: "terms" }
  /** With the bank when the API said what became of it. */
  | { state: "ended"; bank?: Bank }
  | Stopped;
/** What became of an answer about a possible copy. */
export type Settled =
  | { state: "answered"; bank: Bank }
  /** The question is no longer open, and this answer may not be the reason. */
  | { state: "settled"; bank?: Bank }
  /** Access is over, and the question went with it. */
  | { state: "ended" };
export type Answered = Settled | Stopped;
export type Disconnected =
  | { state: "disconnected"; bank: Bank }
  | { state: "refused"; problem: string; late?: boolean };

// A bank can take a minute to answer the API, and a request here ends after ten seconds.
const WAITS_MS = [2_000, 5_000, 10_000, 15_000, 15_000];

// The API gives up on a request that long after it began.
const UNCLEAR_MS = 5 * 60_000;
// A request that ran this long was cut off here, and may still go on at the API.
const CUT_OFF_MS = 9_000;

const UNREACHABLE = "The bank service could not be reached. Try again.";
const NOT_SHARED =
  "Nothing new was shared. Your balances and transactions are not affected.";
const USED_UP =
  "That sign-in can’t be used any more. Reload the page to see if your bank was connected. If not, wait a few minutes before you start again, because the number of tries is limited.";
const TOO_MANY =
  "Too many of your bank sign-ins ended without a connection, so no new one can start. Nothing was connected. Whoever invited you to aadaa can allow more.";

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * What got no clear answer and may still go through, by the ID of its consent or
 * connection. It outlives the page.
 */
const expected = new Map<
  string,
  { ownerSession: string | null; until: number; signIn: boolean }
>();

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
/**
 * What the list says about an answer whose reply was lost. Null while its question is
 * still open.
 */
export function whatBecame(
  banks: readonly Bank[],
  id: string,
  copy: Copy,
  same_as: string | null,
): Settled | null {
  const bank = banks.find((row) => row.id === id);
  if (!bank || isOver(bank)) return { state: "ended" };
  if (bank.possible_copies.some((row) => row.id === copy.id)) return null;
  // Without this answer, another one was given or the bank no longer lists it.
  const answer = bank.answered_copies.find((row) => row.id === copy.id);
  return answer?.same_as === same_as
    ? { state: "answered", bank }
    : { state: "settled", bank };
}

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

  function expectMore(id: string, signIn: boolean) {
    const mine = { ownerSession, until: Date.now() + UNCLEAR_MS, signIn };
    expected.set(id, mine);
    return mine;
  }

  const awaited = () =>
    [...expected.values()].filter(
      (one) => one.ownerSession === ownerSession && Date.now() < one.until,
    );

  /** Remembers what was handed over until its answer is clear. */
  async function noting<T extends { state: string }>(
    consent: string,
    signIn: boolean,
    answer: Promise<T>,
  ) {
    const mine = expectMore(consent, signIn);
    const result = await answer;
    if (result.state !== "unsure" && expected.get(consent) === mine)
      expected.delete(consent);
    return result;
  }

  const finish = (request: SignIn) =>
    noting(request.consent_id, true, send(request));

  async function send(request: SignIn): Promise<Finished> {
    for (const wait of [...WAITS_MS, null]) {
      const result = await ask((api, options) =>
        api.POST("/v1/connections", { ...options, body: request }),
      );
      if (result?.data) return { state: "connected", bank: result.data };
      const status = result?.response.status;
      if (status === 409) {
        const { connection_id, start_again, limit_reached, detail } =
          (result?.error ?? {}) as Partial<
            components["schemas"]["LinkRefused"]
          >;
        if (limit_reached) return { state: "limit" };
        if (connection_id)
          return {
            state: "duplicate",
            existing: connection_id,
            institution: request.institution_id,
            detail: detail ?? "",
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
    /** The institution that the owner chose to connect a second time. */
    duplicateOf: string | null,
    openPlaid: OpenPlaid,
  ): Promise<Connected> {
    const started = await ask((api, options) =>
      api.POST("/v1/connections/link-token", {
        ...options,
        body: { consent_version },
      }),
    );
    if (started?.response.status === 422) return { state: "terms" };
    if (started?.response.status === 409) {
      const refusal = started.error as Partial<
        components["schemas"]["LinkRefused"]
      >;
      return refusal?.limit_reached === false
        ? { state: "stopped", message: TOO_MANY }
        : { state: "limit" };
    }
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
      // They may pick another bank this time, which then needs its own warning.
      link_duplicate: institutionId === duplicateOf,
    });
  }

  /**
   * Looks whether a request went through whose answer got lost. One that was cut off
   * here may still be at work, so that one gets a little longer.
   */
  async function look(
    id: string,
    began: number,
    wentThrough: (bank: Bank) => boolean,
  ) {
    const late = Date.now() - began >= CUT_OFF_MS;
    let now: Bank | undefined;
    for (const wait of late ? [0, 5_000, 10_000] : [0]) {
      if (wait) await pause(wait);
      now = (await list())?.find((bank) => bank.id === id);
      if (now && wentThrough(now)) return { bank: now };
    }
    if (late) expectMore(id, false);
    return { late, connected: now !== undefined };
  }

  /** "unreached" or "late" when it is not clear what became of it. */
  async function resume(
    id: string,
  ): Promise<Bank | "refused" | "unreached" | "late"> {
    const began = Date.now();
    const result = await ask((api, options) =>
      api.POST("/v1/connections/{connection_id}/resume", {
        ...options,
        ...at(id),
      }),
    );
    if (result?.data) return result.data;
    if (result?.response.status === 409) return "refused";
    const { bank, late } = await look(
      id,
      began,
      ({ state }) => state === "active",
    );
    return bank ?? (late ? "late" : "unreached");
  }

  /** Whether a refusal means that access is over, so nothing can be repaired. */
  async function hasEnded(id: string) {
    const now = (await list())?.find((bank) => bank.id === id);
    return now !== undefined && isOver(now);
  }

  const finishSharing = (id: string, consent: string) =>
    noting(consent, false, sendConsent(id, consent));

  async function sendConsent(id: string, consent_id: string): Promise<Shared> {
    for (const wait of [...WAITS_MS, null]) {
      const result = await ask((api, options) =>
        api.POST("/v1/connections/{connection_id}/investments", {
          ...options,
          ...at(id),
          body: { consent_id },
        }),
      );
      // The API repeats its answer even if access has ended since.
      if (result?.data)
        return {
          state: isOver(result.data) ? "ended" : "shared",
          bank: result.data,
        };
      const status = result?.response.status;
      if (status === 422) return { state: "terms" };
      if (status && status < 500)
        return (await hasEnded(id))
          ? { state: "ended" }
          : {
              state: "stopped",
              message: `Your bank did not accept this yet. ${NOT_SHARED} Wait a few minutes, then try again.`,
            };
      if (wait !== null) await pause(wait);
    }
    return { state: "unsure", consent: consent_id };
  }

  /** `became` tells what the list says of an answer whose reply was lost. */
  async function sayWhich(
    method: "POST" | "PUT",
    id: string,
    copy_id: string,
    same_as: string | null,
    became: (banks: readonly Bank[]) => Settled | null,
  ): Promise<Answered> {
    const began = Date.now();
    const path = "/v1/connections/{connection_id}/possible-copies/{copy_id}";
    const result = await ask((api, options) => {
      const request = {
        ...options,
        params: { path: { connection_id: id, copy_id } },
        body: { same_as },
      };
      return method === "PUT"
        ? api.PUT(path, request)
        : api.POST(path, request);
    });
    const status = result?.response.status;
    if (status === 404) {
      const banks = await list();
      const bank = banks?.find((row) => row.id === id);
      return {
        state: banks && (!bank || isOver(bank)) ? "ended" : "settled",
      };
    }
    if (status === 422)
      return {
        state: "stopped",
        message:
          "That account is no longer one of the choices. Look at the question again.",
      };
    // An update follows by itself, or the answer may still get through.
    expectMore(copy_id, false);
    if (result?.data) return { state: "answered", bank: result.data };
    // The reply was lost, so look what the list says now.
    const cutOff = Date.now() - began >= CUT_OFF_MS;
    for (const wait of cutOff ? [0, 5_000, 10_000] : [0]) {
      if (wait) await pause(wait);
      const banks = await list();
      const now = banks && became(banks);
      if (now) return now;
    }
    return {
      state: "stopped",
      late: true,
      message:
        "We could not confirm that your answer was saved. Wait a minute. If nothing has changed here then, answer again.",
    };
  }

  return {
    list,

    async links(): Promise<Links | null> {
      const result = await ask((api, options) =>
        api.GET("/v1/connections/links", options),
      );
      return result?.data ?? null;
    },

    finish,
    finishSharing,
    connect,

    /** Whether the list may still change because of something without a clear answer. */
    mayTurnUp: () => awaited().length > 0,

    /** Whether a bank may still appear from a sign-in without a clear answer. */
    mayConnect: () => awaited().some(({ signIn }) => signIn),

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
      if (first === "unreached")
        return { state: "stopped", message: UNREACHABLE };
      if (first === "late")
        return {
          state: "stopped",
          late: true,
          message:
            "Your bank is taking longer than usual, and this may still work. Wait a minute, then try again if nothing has changed here.",
        };
      if (first !== "refused") return { state: "resumed", bank: first };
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
      if (second === "unreached" || second === "late")
        return {
          state: "stopped",
          late: second === "late",
          message:
            "You signed in, but we could not confirm that updates started. Try again. You may not have to sign in a second time.",
        };
      if (second !== "refused") return { state: "resumed", bank: second };
      if (await hasEnded(id)) return { state: "ended" };
      return {
        state: "stopped",
        message:
          "Your bank still asks for a new sign-in. Wait a few minutes, then try again.",
      };
    },

    async investmentTerms(): Promise<Terms | null> {
      const result = await ask((api, options) =>
        api.GET("/v1/connections/consent/investments", options),
      );
      return result?.data ?? null;
    },

    /** Adds investments to the same connection. Its accounts stay as they are. */
    async share(
      id: string,
      consent_version: string,
      openPlaid: OpenPlaid,
    ): Promise<Shared> {
      const started = await ask((api, options) =>
        api.POST("/v1/connections/{connection_id}/investments/link-token", {
          ...options,
          ...at(id),
          body: { consent_version },
        }),
      );
      if (started?.response.status === 422) return { state: "terms" };
      if (!started?.data)
        return (await hasEnded(id))
          ? { state: "ended" }
          : {
              state: "stopped",
              message: `Sharing investments is not available right now. ${NOT_SHARED} Try again later.`,
            };
      const signIn = await openPlaid(started.data.link_token);
      checkSession();
      if (signIn.state !== "finished")
        return whyPlaidStopped(signIn, NOT_SHARED);
      return finishSharing(id, started.data.consent_id);
    },

    /** Says which account a possible copy is, or null for another. */
    answerCopy: (id: string, copy: Copy, same_as: string | null) =>
      sayWhich("POST", id, copy.id, same_as, (banks) =>
        whatBecame(banks, id, copy, same_as),
      ),

    /** Says it again, for one that was answered. The worker carries it out later. */
    changeAnswer: (id: string, copy: Copy, same_as: string | null) =>
      sayWhich("PUT", id, copy.id, same_as, (banks) => {
        const bank = banks.find((row) => row.id === id);
        if (!bank || isOver(bank)) return { state: "ended" };
        const answer = bank.answered_copies.find((row) => row.id === copy.id);
        if (!answer) return { state: "settled", bank };
        // One that is late was given before, so this one may not have arrived.
        return answer.same_as === same_as && !answer.change_is_late
          ? { state: "answered", bank }
          : null;
      }),

    async disconnect(id: string, code: string): Promise<Disconnected> {
      checkSession();
      const { value: confirmation_id, problem } = await confirmWithCode(
        session,
        { action: "disconnect", connection_id: id },
        code,
      );
      checkSession();
      if (problem !== undefined) return { state: "refused", problem };
      const began = Date.now();
      const result = await ask((api, options) =>
        api.DELETE("/v1/connections/{connection_id}", {
          ...options,
          params: { path: { connection_id: id }, query: { confirmation_id } },
        }),
      );
      if (result?.data) return { state: "disconnected", bank: result.data };
      if (result?.response.status === 403)
        return { state: "refused", problem: codeRefusal(result.error) };
      const { bank, late, connected } = await look(
        id,
        began,
        ({ withdrawn_at }) => withdrawn_at !== null,
      );
      if (bank) return { state: "disconnected", bank };
      return {
        state: "refused",
        late,
        problem: late
          ? "This is taking longer than usual, and the bank may still be disconnected in a moment. Wait a minute. If nothing has changed here, try again with a new code."
          : connected
            ? "We could not confirm this, and the bank is still connected. Try again with the next code that your app shows."
            : "We could not confirm this. The bank may be disconnected already. Reload the page to check.",
      };
    },
  };
}

export type BankSource = ReturnType<typeof bankSource>;
