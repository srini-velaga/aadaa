import {
  GoTrueClient,
  isAuthError,
  isAuthSessionMissingError,
  type Session as StoredSession,
} from "@supabase/auth-js";
import { createApiClient } from "@finance/api-client";
import type {
  Authenticator,
  AuthenticatorSetup,
  AuthErrorState,
  AuthFlowState,
  AuthMfaInput,
  AuthPendingAction,
  AuthSignInInput,
  SignedOutReason,
} from "../components/auth/auth.types";
import type { SignInConfig } from "./config";
import { LOADING, type SessionSnapshot } from "./snapshot";

const KEY = "aadaa-session";
const TIMEOUT_MS = 10_000;

type Api = ReturnType<typeof createApiClient>;
type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

/** A failure with wording of its own. */
class SessionProblem extends Error {}

/** Either what was asked for, or what to tell the person. */
export type Outcome<T> =
  { value: T; problem?: undefined } | { value?: undefined; problem: string };

const NO_MATCH =
  "That code did not match. Check your authenticator app and try again.";

function unwrap<R extends { data: unknown; error: unknown }>(result: R) {
  if (result.error) throw result.error;
  return result.data as NonNullable<R["data"]>;
}

function timedFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
  stop = new AbortController(),
) {
  setTimeout(() => stop.abort(), TIMEOUT_MS);
  return fetch(input, { ...init, cache: "no-store", signal: stop.signal });
}

/** Whether Supabase says that a session no longer exists. */
function isGone(error: unknown) {
  return (
    isAuthSessionMissingError(error) ||
    (isAuthError(error) &&
      ["refresh_token_not_found", "session_expired"].includes(error.code ?? ""))
  );
}

/** Reads a token without trusting it. Only the API decides what it is worth. */
function claims(token: string): { aal?: string; session_id?: string } {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload));
  } catch {
    return {};
  }
}

// Server messages can repeat what was typed, so none of them are shown or logged.
function describe(error: unknown): AuthErrorState {
  if (error instanceof SessionProblem)
    return { kind: "transient", message: error.message, canRetry: true };
  if (isAuthError(error) && error.code === "otp_expired")
    return {
      kind: "invalid_code",
      message:
        "That code is wrong or has expired. Check it, or ask for a new one.",
      canRetry: false,
    };
  if (isAuthError(error) && error.status === 429)
    return {
      kind: "rate_limited",
      message: "Too many attempts. Wait a minute, then try again.",
      canRetry: true,
    };
  return {
    kind: "transient",
    message: "Sign-in is not available right now. Try again in a moment.",
    canRetry: true,
  };
}

function signedOut(reason?: SignedOutReason): AuthFlowState {
  return reason ? { step: "signed_out", reason } : { step: "signed_out" };
}

/**
 * One browser tab's Supabase session. Tokens stay in this tab's storage and end
 * with it. The API receives only the access token. See ADR 0015.
 */
export function createSession(
  { issuer, publishableKey }: SignInConfig,
  { storage, origin }: { storage: Storage; origin: string },
) {
  const listeners = new Set<() => void>();
  let snapshot = LOADING;
  // Rises whenever the session changes, so that late answers are dropped.
  let generation = 0;
  let retryAction: (() => Promise<void>) | null = null;
  // Stops requests for a session that is over, which would store it again.
  let ended = new AbortController();
  // Whether the stored session came from this sign-in's email code.
  let emailVerified = false;
  // The session behind what is on screen, at either level.
  let shownId: string | null = null;
  let lastChange: Promise<unknown> = Promise.resolve();

  const wasStored = storage.getItem(KEY) !== null;
  // auth-js sends whole sessions to every tab that uses the same key, so each
  // tab gives it a different one. Storage keeps one name, to survive a reload.
  const tabKey = `${KEY}-${crypto.randomUUID()}`;
  const auth = new GoTrueClient({
    url: issuer,
    headers: { apikey: publishableKey },
    storageKey: tabKey,
    storage: {
      getItem: (key) => storage.getItem(key.replace(tabKey, KEY)),
      setItem: (key, value) => storage.setItem(key.replace(tabKey, KEY), value),
      removeItem: (key) => storage.removeItem(key.replace(tabKey, KEY)),
    },
    detectSessionInUrl: false,
    fetch: (input, init) => {
      const stop = new AbortController();
      ended.signal.addEventListener("abort", () => stop.abort());
      return timedFetch(input, init, stop);
    },
  });
  const api = createApiClient(`${origin}/api/private`);
  const channel =
    typeof window === "undefined" ? null : new BroadcastChannel(`${KEY}-ended`);

  function emit(patch: Partial<SessionSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listener of listeners) listener();
  }

  function stored(): StoredSession | null {
    try {
      return JSON.parse(storage.getItem(KEY) ?? "null");
    } catch {
      return null;
    }
  }

  function storedId() {
    return claims(stored()?.access_token ?? "").session_id ?? null;
  }

  function clear() {
    ended.abort();
    ended = new AbortController();
    emailVerified = false;
    shownId = null;
    storage.removeItem(KEY);
  }

  /** Forgets the session at once, without waiting for any server. */
  function forget(reason?: SignedOutReason) {
    generation += 1;
    retryAction = null;
    clear();
    emit({ ...LOADING, flow: signedOut(reason) });
  }

  async function run(
    pendingAction: Exclude<AuthPendingAction, null>,
    work: () => Promise<Partial<SessionSnapshot>>,
  ) {
    const mine = ++generation;
    retryAction = null;
    emit({ pendingAction, error: null, statusMessage: null });
    let result: Partial<SessionSnapshot>;
    let failed = false;
    try {
      result = await work();
    } catch (error) {
      failed = true;
      result = { error: describe(error) };
    }
    if (mine !== generation) return;
    if (failed) retryAction = () => run(pendingAction, work);
    emit({ pendingAction: null, ...result });
  }

  function request(token: string) {
    return {
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    } as const;
  }

  /** Works out the step from the stored session. */
  async function resume(): Promise<Partial<SessionSnapshot>> {
    const session = stored();
    if (!session) return { flow: signedOut(), sessionId: null };
    const { aal, session_id } = claims(session.access_token);
    const email = session.user.email ?? "";
    shownId = session_id ?? null;
    if (aal === "aal2" && session_id)
      return {
        flow: { step: "authenticated", user: { email } },
        sessionId: session_id,
      };
    const { totp } = unwrap(await auth.mfa.listFactors());
    if (totp.length)
      return {
        flow: {
          step: "mfa_challenge",
          email,
          method: "authenticator",
          challengeStatus: "active",
        },
        sessionId: null,
      };
    // Supabase refuses to add one here if the account already has one.
    return {
      flow: {
        step: "authenticator_setup",
        email,
        setup: null,
        codeStatus: "active",
      },
      sessionId: null,
    };
  }

  /** Asks Supabase for a new authenticator. It counts only once confirmed. */
  async function enroll(): Promise<AuthenticatorSetup> {
    const { all } = unwrap(await auth.mfa.listFactors());
    const names = new Set<string | undefined>();
    for (const { id: factorId, status, friendly_name } of all)
      // An unfinished one can't be shown again, and would keep its name.
      if (status === "verified") names.add(friendly_name);
      else unwrap(await auth.mfa.unenroll({ factorId }));
    let number = 1;
    while (names.has(`Authenticator ${number}`)) number += 1;
    const { id, totp } = unwrap(
      await auth.mfa.enroll({
        factorType: "totp",
        issuer: "aadaa",
        friendlyName: `Authenticator ${number}`,
      }),
    );
    const svg = totp.qr_code.slice(totp.qr_code.indexOf("<"));
    return {
      id,
      qrCode: `data:image/svg+xml,${encodeURIComponent(svg)}`,
      secret: totp.secret,
      uri: totp.uri,
    };
  }

  /** Whether the code belongs to one of these authenticators. */
  async function matches(code: string, factors: { id: string }[]) {
    for (const { id: factorId } of factors) {
      const { error } = await auth.mfa.challengeAndVerify({ factorId, code });
      if (!error) return true;
      if (error.code !== "mfa_verification_failed") throw error;
    }
    return false;
  }

  /**
   * Runs a change to the authenticators for the session on screen. One at a time,
   * so that cancelling can't delete a backup that is just being accepted.
   */
  function manage<T>(work: () => Promise<T>): Promise<Outcome<T>> {
    const { sessionId } = snapshot;
    const check = () => {
      if (!sessionId || sessionId !== snapshot.sessionId)
        throw new SessionProblem("Your session ended. Sign in again.");
    };
    const change = lastChange.then(async (): Promise<Outcome<T>> => {
      try {
        check();
        const value = await work();
        check();
        return { value };
      } catch (error) {
        return { problem: describe(error).message };
      }
    });
    lastChange = change;
    return change;
  }

  /**
   * Ends a session that this tab has already forgotten. Resolves to true when the
   * server confirms, or false when the session was already gone. Can be repeated.
   */
  function ending({ access_token, refresh_token }: StoredSession) {
    const send = async () => {
      const options = request(access_token);
      const { response } = await api.POST("/v1/auth/sign-out", options);
      return response.status;
    };
    return async () => {
      let status = await send();
      if (status === 401) {
        // The token may only have expired, so ask Supabase for a new one.
        const spare = new GoTrueClient({
          url: issuer,
          headers: { apikey: publishableKey },
          storageKey: `${KEY}-${crypto.randomUUID()}`,
          persistSession: false,
          autoRefreshToken: false,
          detectSessionInUrl: false,
          skipAutoInitialize: true,
          fetch: (input, init) => timedFetch(input, init),
        });
        const { data, error } = await spare.refreshSession({ refresh_token });
        if (isGone(error)) return false;
        if (!data.session) throw error;
        ({ access_token, refresh_token } = data.session);
        status = await send();
      }
      if (status !== 204) throw new Error("Not confirmed");
      return true;
    };
  }

  async function sendCode(email: string) {
    const { error } = await auth.signInWithOtp({
      email,
      options: { shouldCreateUser: false },
    });
    // An unknown address must look the same as a known one.
    if (error && error.code !== "otp_disabled") throw error;
    return new Date().toLocaleTimeString([], {
      hour: "numeric",
      minute: "2-digit",
    });
  }

  auth.onAuthStateChange((event) => {
    if (event === "SIGNED_OUT" && shownId) forget("session_expired");
  });

  function endWithOtherTab(id: unknown) {
    if (id && id === storedId()) forget("user_signed_out");
  }
  channel?.addEventListener("message", ({ data }) => endWithOtherTab(data));
  if (typeof window !== "undefined")
    window.addEventListener("pageshow", () => {
      // The browser can bring back an old page with private data or a setup
      // key still on it.
      if (shownId && shownId !== storedId()) forget("session_expired");
    });

  async function start() {
    const mine = generation;
    let next: Partial<SessionSnapshot>;
    try {
      // Refreshes a session that is about to expire.
      unwrap(await auth.getSession());
      next =
        wasStored && !stored()
          ? { flow: signedOut("session_expired") }
          : await resume();
    } catch (error) {
      next =
        wasStored && !stored()
          ? { flow: signedOut("session_expired") }
          : { flow: signedOut(), error: describe(error) };
    }
    if (mine !== generation) return;
    if (next.error?.canRetry) retryAction = start;
    emit({ error: null, ...next });
  }
  void start();

  async function signOut() {
    const session = stored();
    channel?.postMessage(storedId());
    forget("user_signed_out");
    if (!session) return;
    const end = ending(session);
    await run("signing_out", async () => {
      try {
        return (await end())
          ? {}
          : {
              statusMessage:
                "You have signed out. The server had already ended this session.",
            };
      } catch {
        throw new SessionProblem(
          "You are signed out in this tab, but the server did not confirm that the session ended. Retry before you leave this page.",
        );
      }
    });
  }

  return {
    signOut,
    getSnapshot: () => snapshot,

    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },

    async signIn({ email }: AuthSignInInput) {
      // One that could not be restored must not mix with the new sign-in.
      clear();
      await run("signing_in", async () => ({
        flow: {
          step: "verification_required",
          email,
          sentAtLabel: await sendCode(email),
          resendCount: 0,
        },
      }));
    },

    async resendCode() {
      const { flow } = snapshot;
      if (flow?.step !== "verification_required") return;
      await run("resending_verification", async () => ({
        flow: {
          ...flow,
          sentAtLabel: await sendCode(flow.email),
          resendCount: flow.resendCount + 1,
        },
      }));
    },

    async verifyEmail(token: string) {
      const { flow } = snapshot;
      if (flow?.step !== "verification_required") return;
      const { email } = flow;
      await run("confirming_verification", async () => {
        // The code works once. Trying again continues from the session it opened.
        if (!emailVerified)
          unwrap(await auth.verifyOtp({ email, token, type: "email" }));
        emailVerified = true;
        return resume();
      });
    },

    async verifyMfa({ code }: AuthMfaInput) {
      const { flow } = snapshot;
      if (flow?.step !== "mfa_challenge") return;
      emit({ flow: { ...flow, challengeStatus: "active" } });
      await run("verifying_mfa", async () => {
        const { totp } = unwrap(await auth.mfa.listFactors());
        if (await matches(code, totp)) return resume();
        return { flow: { ...flow, challengeStatus: "invalid" } };
      });
    },

    /** Shows a new QR code and key, replacing any from an unfinished setup. */
    async startSetup() {
      const { flow } = snapshot;
      if (flow?.step !== "authenticator_setup") return;
      await run("starting_setup", async () => {
        const { totp } = unwrap(await auth.mfa.listFactors());
        if (totp.length) return resume();
        return {
          flow: { ...flow, setup: await enroll(), codeStatus: "active" },
        };
      });
    },

    /** For leaving the page. Pages share this session, so the key would stay. */
    hideSetup() {
      const { flow } = snapshot;
      if (flow?.step !== "authenticator_setup") return;
      generation += 1;
      retryAction = null;
      emit({
        flow: { ...flow, setup: null, codeStatus: "active" },
        pendingAction: null,
        error: null,
      });
    },

    async confirmSetup(code: string) {
      const { flow } = snapshot;
      if (flow?.step !== "authenticator_setup" || !flow.setup) return;
      const { id } = flow.setup;
      emit({ flow: { ...flow, codeStatus: "active" } });
      await run("verifying_mfa", async () => {
        const { all, totp } = unwrap(await auth.mfa.listFactors());
        // Another tab may have finished first. Then this is a normal sign-in.
        if (totp.length) return resume();
        if (!all.some((factor) => factor.id === id))
          return {
            flow: { ...flow, setup: await enroll(), codeStatus: "active" },
            error: {
              kind: "expired_challenge",
              message:
                "That setup is no longer valid. Remove it from your app and scan the new code.",
              canRetry: false,
            },
          };
        if (await matches(code, [{ id }])) return resume();
        return { flow: { ...flow, codeStatus: "invalid" } };
      });
    },

    /**
     * The authenticators of a signed-in person. Adding and removing need a code
     * from one they have now, so an unattended screen is not enough.
     */
    authenticators: {
      list: () =>
        manage(async (): Promise<Authenticator[]> => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          return totp.map(({ id, friendly_name, created_at }) => ({
            id,
            name: friendly_name || "Authenticator",
            addedAt: created_at,
          }));
        }),

      /** Enters a new code, for an API action that accepts only a fresh one. */
      check: (code: string) =>
        manage(async () => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          if (!(await matches(code, totp))) throw new SessionProblem(NO_MATCH);
          return true;
        }),

      add: (code: string) =>
        manage(async () => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          if (!(await matches(code, totp))) throw new SessionProblem(NO_MATCH);
          return enroll();
        }),

      confirm: (id: string, code: string) =>
        manage(async () => {
          const { all } = unwrap(await auth.mfa.listFactors());
          if (!all.some((factor) => factor.id === id))
            throw new SessionProblem(
              "That setup is no longer valid. Remove it from your app and start again.",
            );
          if (!(await matches(code, [{ id }])))
            throw new SessionProblem(NO_MATCH);
          return true;
        }),

      /** An unfinished one still works for whoever saw its key, so drop it. */
      cancel: (id: string) =>
        manage(async () => {
          const { data, error } = await auth.mfa.listFactors();
          const pending = data?.all.some(
            (factor) => factor.id === id && factor.status === "unverified",
          );
          const failed =
            error ??
            (pending && (await auth.mfa.unenroll({ factorId: id })).error);
          if (failed)
            throw new SessionProblem(
              "This setup could not be cancelled, so its key still works. Try again.",
            );
          return true;
        }),

      remove: (id: string, code: string) =>
        manage(async () => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          const kept = totp.filter((factor) => factor.id !== id);
          if (!kept.length)
            throw new SessionProblem(
              "Add another authenticator before you remove this one.",
            );
          if (!(await matches(code, kept)))
            throw new SessionProblem(
              "That code did not match. Use the authenticator you are keeping.",
            );
          // Whoever has the lost device may be signed in on it. End that first,
          // because without the authenticator the page would offer no way to.
          // auth.signOut would report success even when Supabase refuses.
          const { session } = unwrap(await auth.getSession());
          const { error } = await auth.admin.signOut(
            session?.access_token ?? "",
            "others",
          );
          if (error)
            throw new SessionProblem(
              "Your other devices could not be signed out, so nothing was removed. Try again in a moment.",
            );
          // Already gone if the answer to an earlier try was lost.
          if (kept.length < totp.length)
            unwrap(await auth.mfa.unenroll({ factorId: id }));
          return true;
        }),
    },

    /** After the email step there is a session, so leaving must end it. */
    back: () => (stored() ? signOut() : forget()),

    retry: async () => retryAction?.(),

    /** Calls the API as this session. Rejects if the session ends meanwhile. */
    async call<T extends { response: Response }>(
      send: (api: Api, options: ReturnType<typeof request>) => Promise<T>,
    ): Promise<T> {
      const { sessionId } = snapshot;
      const { session } = unwrap(await auth.getSession());
      if (
        !session ||
        !sessionId ||
        sessionId !== snapshot.sessionId ||
        sessionId !== claims(session.access_token).session_id
      )
        throw new Error("Not signed in");
      const result = await send(api, request(session.access_token));
      if (sessionId !== snapshot.sessionId) throw new Error("Session changed");
      if (result.response.status === 401) {
        forget("session_expired");
        // It can still be open at Supabase, for someone the API does not know.
        void ending(session)().catch(() => {});
        throw new Error("Session ended");
      }
      return result;
    },
  };
}

export type Session = ReturnType<typeof createSession>;
