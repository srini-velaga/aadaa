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
import {
  ACTIVITY_KEY,
  IDLE_LIMIT_MS,
  LOADING,
  SESSION_KEY as KEY,
  type SessionSnapshot,
} from "./snapshot";

const TIMEOUT_MS = 10_000;
/** How long before the limit the warning shows. */
const WARNING_MS = 2 * 60_000;
/** How often use of the page is noted, at most. */
const NOTE_EVERY_MS = 5_000;
/** When to try again to end a session, as after waking without a network. */
const END_AGAIN_MS = [10_000, 60_000, 5 * 60_000, 15 * 60_000];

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
function claims(token: string): {
  aal?: string;
  session_id?: string;
  iat?: number;
} {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload));
  } catch {
    return {};
  }
}

function parse(text: string | null): StoredSession | null {
  try {
    return JSON.parse(text ?? "null");
  } catch {
    return null;
  }
}

function idOf(session: StoredSession | null) {
  return claims(session?.access_token ?? "").session_id ?? null;
}

const issuedAt = (session: StoredSession | null) =>
  claims(session?.access_token ?? "").iat ?? 0;

const isFull = (session: StoredSession | null) =>
  claims(session?.access_token ?? "").aal === "aal2";

/**
 * Lets one tab at a time change the tokens. Supabase ends a session whose refresh
 * token is used again later than ten seconds after the first time.
 */
async function oneTabAtATime<T>(work: () => Promise<T>): Promise<T> {
  const waiting = AbortSignal.timeout(TIMEOUT_MS);
  let started = false;
  try {
    return await navigator.locks.request(
      `${KEY}-tokens`,
      { signal: waiting },
      () => {
        started = true;
        return work();
      },
    );
  } catch (error) {
    if (started || !waiting.aborted) throw error;
    // A working tab is done by now. The browser may have paused the one that is not.
    return work();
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
 * The Supabase session as one browser tab sees it. A finished sign-in is in `shared`,
 * which every tab of the browser reads, and an unfinished one in this tab's `own`.
 * The API receives only the access token. See ADR 0015.
 */
export function createSession(
  { issuer, publishableKey }: SignInConfig,
  { own, shared, origin }: { own: Storage; shared: Storage; origin: string },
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
  // Sessions that have ended, in any tab. A late answer must not store them again.
  const over = new Set<string>();
  // When a tab was last used, as far as this one knows.
  let lastUsed = 0;
  // The same for this tab alone, which is what an unfinished sign-in goes by.
  let lastInput = Date.now();
  // What start() opens or could not open. Trying that again is up to the person.
  let tried: string | null = null;
  // Lets the other tabs go on once new tokens are stored.
  let tokensStored = () => {};

  // auth-js sends whole sessions to every tab that uses the same key, so each
  // tab gives it a different one. Storage keeps one name, for every tab.
  const tabKey = `${KEY}-${crypto.randomUUID()}`;
  const auth = new GoTrueClient({
    url: issuer,
    headers: { apikey: publishableKey },
    storageKey: tabKey,
    storage: {
      getItem: (key) => {
        if (key !== tabKey) return own.getItem(key.replace(tabKey, KEY));
        const session = stored();
        return session && JSON.stringify(session);
      },
      setItem: (key, value) => {
        if (key === tabKey) store(JSON.parse(value));
        else own.setItem(key.replace(tabKey, KEY), value);
      },
      removeItem: (key) => {
        if (key !== tabKey) own.removeItem(key.replace(tabKey, KEY));
        else if (own.getItem(KEY) !== null) own.removeItem(KEY);
        else if (stored()) removeShared();
      },
    },
    detectSessionInUrl: false,
    fetch: (input, init) => {
      const stop = new AbortController();
      ended.signal.addEventListener("abort", () => stop.abort());
      const send = () => timedFetch(input, init, stop);
      const { pathname } = new URL(String(input));
      const renews = pathname.endsWith("/token");
      if (!renews && !/\/factors\/[^/]+\/verify$/.test(pathname)) return send();
      return new Promise((resolve, reject) => {
        oneTabAtATime(async () => {
          const known = renews && alreadyRenewed(String(init?.body));
          if (known) return resolve(known);
          const response = await send();
          const answer = new Response(await response.arrayBuffer(), response);
          if (!response.ok) return resolve(answer);
          await new Promise<void>((done) => {
            tokensStored = done;
            // In case the library drops them, as after signing out.
            setTimeout(done, 1_000);
            resolve(answer);
          });
        }).catch(reject);
      });
    },
  });
  const api = createApiClient(`${origin}/api/private`);

  function emit(patch: Partial<SessionSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listener of listeners) listener();
  }

  function inShared() {
    return parse(shared.getItem(KEY));
  }

  /** How long until everyone is signed out. Zero or less once it is too late. */
  function timeLeft() {
    const used = Number(shared.getItem(ACTIVITY_KEY));
    const ago = Date.now() - used;
    // A time in the future says nothing, as when the clock was turned back.
    if (!(ago > -60_000)) return 0;
    lastUsed = used;
    return IDLE_LIMIT_MS - ago;
  }

  function noteUse() {
    lastUsed = Date.now();
    shared.setItem(ACTIVITY_KEY, String(lastUsed));
  }

  /** The session this tab may use. Never one that another tab has replaced or ended. */
  function stored(): StoredSession | null {
    const session = parse(own.getItem(KEY)) ?? inShared();
    const id = idOf(session);
    if (!id || over.has(id) || (shownId && shownId !== id)) return null;
    return isFull(session) && timeLeft() <= 0 ? null : session;
  }

  function store(session: StoredSession) {
    // Runs once this function is done.
    queueMicrotask(tokensStored);
    const id = idOf(session);
    const before = inShared();
    if (!id || over.has(id)) return;
    if (!isFull(session)) {
      // Supabase can take a finished session back to the first level.
      if (idOf(before) === id) removeShared();
      own.setItem(KEY, JSON.stringify(session));
      return;
    }
    const finishing = idOf(parse(own.getItem(KEY))) === id;
    // Another tab has ended or replaced it.
    if (!finishing && idOf(before) !== id) return;
    // This tab was paused, and others have renewed the tokens since.
    if (!finishing && issuedAt(before) > issuedAt(session)) return;
    if (finishing) noteUse();
    shared.setItem(KEY, JSON.stringify(session));
    own.removeItem(KEY);
    endUnused(before);
  }

  /** The answer to a renewal that another tab has done, or that came too late. */
  function alreadyRenewed(body: string) {
    checkActivity();
    const session = stored();
    if (!session)
      return Response.json(
        { error_code: "refresh_token_not_found" },
        { status: 400 },
      );
    const { refresh_token } = JSON.parse(body);
    return refresh_token === session.refresh_token
      ? null
      : Response.json(session);
  }

  function removeShared() {
    shared.removeItem(KEY);
    shared.removeItem(ACTIVITY_KEY);
  }

  function clear() {
    ended.abort();
    ended = new AbortController();
    emailVerified = false;
    own.removeItem(KEY);
    if (shownId) {
      over.add(shownId);
      if (idOf(inShared()) === shownId) removeShared();
    }
    shownId = null;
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

  function opened(session: StoredSession): Partial<SessionSnapshot> {
    shownId = idOf(session);
    return {
      flow: {
        step: "authenticated",
        user: { email: session.user.email ?? "" },
      },
      sessionId: shownId,
    };
  }

  /** Works out the step from the stored session. */
  async function resume(): Promise<Partial<SessionSnapshot>> {
    const session = stored();
    if (!session) return { flow: signedOut(), sessionId: null };
    if (isFull(session)) return opened(session);
    const email = session.user.email ?? "";
    shownId = idOf(session);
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
      checkActivity();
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

  /** Ends a session that no tab will use again. Nobody waits for the answer. */
  function endUnused(session: StoredSession | null) {
    if (!session || idOf(session) === idOf(inShared())) return;
    const end = ending(session);
    const waits = [...END_AGAIN_MS];
    const attempt = () =>
      void end().catch(() => {
        const wait = waits.shift();
        if (wait) setTimeout(attempt, wait);
      });
    attempt();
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

  /** Opens a sign-in that was finished in another tab, in place of what is here. */
  function follow(session: StoredSession) {
    const unfinished = parse(own.getItem(KEY));
    generation += 1;
    retryAction = null;
    // A duplicated tab can hold the first half of the same one.
    if (shownId === idOf(session)) shownId = null;
    clear();
    endUnused(unfinished);
    emit({ ...LOADING, ...opened(session) });
  }

  /**
   * Compares this tab with the session that all tabs share. Runs every second and
   * before each use, because a timer alone would be late after a computer has slept.
   */
  function checkActivity() {
    let session = inShared();
    let id = idOf(session);
    if (id && over.has(id)) {
      // An answer that was late in another tab stored it again.
      removeShared();
      session = id = null;
    }
    const { sessionId } = snapshot;
    if (sessionId && !id) {
      const idle = Date.now() - lastUsed >= IDLE_LIMIT_MS;
      forget(idle ? "inactive" : "user_signed_out");
    } else if (session && timeLeft() <= 0) {
      if (sessionId) forget("inactive");
      removeShared();
      endUnused(session);
    } else if (session && id !== sessionId) {
      if (id !== tried) follow(session);
    } else if (session) {
      const left = timeLeft();
      const signOutAt = left <= WARNING_MS ? lastUsed + IDLE_LIMIT_MS : null;
      if (signOutAt !== snapshot.signOutAt) emit({ signOutAt });
    } else if (shownId && Date.now() - lastInput >= IDLE_LIMIT_MS) {
      // Half a sign-in opens nothing, but a setup key can be on the screen.
      const unfinished = parse(own.getItem(KEY));
      forget("inactive");
      endUnused(unfinished);
    }
  }

  /** Notes that someone is using the page, unless they came back too late. */
  function noteInput() {
    checkActivity();
    lastInput = Date.now();
    // Once the warning shows, only its button counts.
    if (!snapshot.sessionId || snapshot.signOutAt) return;
    if (Date.now() - lastUsed >= NOTE_EVERY_MS) noteUse();
  }

  if (typeof window !== "undefined") {
    window.addEventListener("storage", ({ key, oldValue, newValue }) => {
      const before = key === KEY ? idOf(parse(oldValue)) : null;
      if (before && before !== idOf(parse(newValue))) over.add(before);
      checkActivity();
    });
    window.addEventListener("pageshow", () => {
      checkActivity();
      // The browser can bring back an old page with a setup key still on it.
      if (shownId && !stored()) forget("session_expired");
    });
    window.addEventListener("visibilitychange", checkActivity);
    for (const input of ["pointerdown", "keydown", "wheel"])
      window.addEventListener(input, noteInput, {
        capture: true,
        passive: true,
      });
    setInterval(checkActivity, 1_000);
  }

  async function start() {
    const mine = generation;
    const full = inShared();
    const left = parse(own.getItem(KEY));
    if (full && timeLeft() <= 0) {
      removeShared();
      endUnused(full);
      if (!left) return emit({ flow: signedOut("inactive") });
    }
    // A finished sign-in goes first. Before RKI-128 it was kept here.
    if (left && (inShared() || isFull(left))) {
      own.removeItem(KEY);
      endUnused(left);
    }
    tried = idOf(inShared());
    const wasStored = stored() !== null;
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
    // Whatever this browser is signed in with, also if another tab replaced it.
    const session = inShared() ?? parse(own.getItem(KEY));
    shownId = idOf(session) ?? shownId;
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
          "You are signed out in this browser, but the server did not confirm that the session ended. Retry before you leave this page.",
        );
      }
    });
  }

  return {
    signOut,

    /** The button of the warning. It can't bring back a session that has ended. */
    stay() {
      checkActivity();
      if (!snapshot.sessionId) return;
      noteUse();
      checkActivity();
    },

    getSnapshot: () => snapshot,

    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },

    async signIn({ email }: AuthSignInInput) {
      // One that could not be restored must not mix with the new sign-in.
      const left = inShared();
      shownId ??= idOf(left);
      clear();
      endUnused(left);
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
      // Read first, because the check can open the next person's session.
      const { sessionId } = snapshot;
      checkActivity();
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
        endUnused(session);
        throw new Error("Session ended");
      }
      return result;
    },
  };
}

export type Session = ReturnType<typeof createSession>;
