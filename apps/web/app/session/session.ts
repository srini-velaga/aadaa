import {
  GoTrueClient,
  isAuthError,
  isAuthSessionMissingError,
  type Session as StoredSession,
  type VerifyPasskeyRegistrationParams,
} from "@supabase/auth-js";
import { createApiClient } from "@finance/api-client";
import type {
  Authenticator,
  AuthenticatorSetup,
  AuthErrorState,
  AuthFlowState,
  AuthPendingAction,
  AuthSignInInput,
  Passkey,
  SignedOutReason,
} from "../components/auth/auth.types";
import type { SignInServer } from "./config";
import { askForPasskey, makePasskey } from "./device";
import { PageLeft, robotCheck } from "./robot-check";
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

const UNKNOWN_PASSKEY =
  "This passkey can't open aadaa. Sign in with your email, then set up a new one in Settings.";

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

/** The others show the reason that a tab tells them, except for its own sign-out. */
const heard = (reason: SignedOutReason): SignedOutReason =>
  reason === "user_signed_out" ? "signed_out_elsewhere" : reason;

/** Whether Supabase says that a session no longer exists. */
function isGone(error: unknown) {
  return (
    isAuthSessionMissingError(error) ||
    (isAuthError(error) &&
      ["refresh_token_not_found", "session_expired"].includes(error.code ?? ""))
  );
}

/** What Supabase answers when a session no longer exists. */
const noSession = () =>
  Response.json({ error_code: "refresh_token_not_found" }, { status: 400 });

/** Reads a token without trusting it. Only the API decides what it is worth. */
function claims(token: string): {
  aal?: string;
  session_id?: string;
  iat?: number;
  amr?: { method?: string; timestamp?: number }[];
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

/**
 * Whether it began with a passkey, which is both steps in one. Such a session is stored
 * only once the API has accepted the passkey, see ADR 0036.
 */
const byPasskey = (session: StoredSession | null) =>
  claims(session?.access_token ?? "").amr?.some(
    ({ method }) => method === "passkey",
  ) ?? false;

/**
 * Whether the person set up their first authenticator during this sign-in. Its codes
 * confirm nothing until they sign in again, see ADR 0022.
 */
function hasJustSetUp(session: StoredSession | null) {
  const began = claims(session?.access_token ?? "").amr?.find(
    ({ method }) => method === "otp",
  )?.timestamp;
  return (
    began !== undefined &&
    !session?.user.factors?.some(
      ({ status, created_at }) =>
        status === "verified" && Date.parse(created_at) < began * 1000,
    )
  );
}

const isFull = (session: StoredSession | null) =>
  claims(session?.access_token ?? "").aal === "aal2" || byPasskey(session);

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

const CANCELED: AuthErrorState = {
  kind: "canceled",
  message: "Passkey sign-in was canceled.",
  canRetry: true,
  during: "using_passkey",
};

/**
 * The private project's codes last this long, see docs/private-environment.md. Supabase
 * gives the same answer to a wrong code as to an old one.
 */
const EMAIL_CODE_LASTS_MS = 10 * 60_000;

// Server messages can repeat what was typed, so none of them are shown or logged.
function describe(error: unknown): AuthErrorState {
  if (error instanceof SessionProblem)
    return { kind: "transient", message: error.message, canRetry: true };
  // Also in a tab from before the robot check was turned on, which knows nothing of it.
  if (isAuthError(error) && error.code === "captcha_failed")
    return {
      kind: "transient",
      message: "Reload this page, then sign in again.",
      canRetry: false,
    };
  // The browser says the same when nobody answers it for too long.
  if (error instanceof DOMException && error.name === "NotAllowedError")
    return CANCELED;
  if (isAuthError(error) && error.code === "webauthn_challenge_expired")
    return {
      kind: "transient",
      message: "That took too long. Try again.",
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
  { issuer, publishableKey, turnstileSiteKey }: SignInServer,
  { own, shared, origin }: { own: Storage; shared: Storage; origin: string },
) {
  const listeners = new Set<() => void>();
  let snapshot = LOADING;
  // Rises whenever the session changes, so that late answers are dropped.
  let generation = 0;
  let retryAction: (() => Promise<void>) | null = null;
  // Whether the stored session came from this sign-in's email code.
  let emailVerified = false;
  /** Takes the device's own prompt for a passkey away. */
  let stopAsking = () => {};
  // The session behind what is on screen, at either level.
  let shownId: string | null = null;
  let lastChange: Promise<unknown> = Promise.resolve();
  // Sessions that have ended, in any tab. A late answer must not store them again.
  const over = new Set<string>();
  // Why another tab ended the session, if it said so.
  let endedBecause: SignedOutReason | null = null;
  // A sign-out that the server has not confirmed.
  let unconfirmed: (() => Promise<unknown>) | null = null;
  // What start() opens or could not open. Trying that again is up to the person.
  let tried: string | null = null;
  // Lets the other tabs go on once new tokens are stored.
  let tokensStored = () => {};

  const api = createApiClient(`${origin}/api/private`);

  function emit(patch: Partial<SessionSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listener of listeners) listener();
  }

  /** Sends a request of the library, or finds its answer in what another tab did. */
  function answer(
    input: RequestInfo | URL,
    init: RequestInit | undefined,
    stop: AbortController,
  ) {
    const send = () => timedFetch(input, init, stop);
    const { pathname } = new URL(String(input));
    const renews = pathname.endsWith("/token");
    if (!renews && !/\/factors\/[^/]+\/verify$/.test(pathname)) return send();
    return new Promise<Response>((resolve, reject) => {
      oneTabAtATime(async () => {
        const known = renews && alreadyRenewed(String(init?.body));
        stop.signal.throwIfAborted();
        if (known) return resolve(known);
        const response = await send();
        const copy = new Response(await response.arrayBuffer(), response);
        if (!response.ok) return resolve(copy);
        await new Promise<void>((done) => {
          tokensStored = done;
          // In case the library drops them, as after signing out.
          setTimeout(done, 1_000);
          resolve(copy);
        });
      }).catch(reject);
    });
  }

  /**
   * The library, for one session only. When the session changes, what is still running
   * for the old one can neither read nor store anything, nor send another request.
   */
  function connect() {
    const ended = new AbortController();
    // auth-js sends whole sessions to every tab that uses the same key, so each
    // client gets a different one. Storage keeps one name, for every tab.
    const clientKey = `${KEY}-${crypto.randomUUID()}`;
    const named = (key: string) => key.replace(clientKey, KEY);
    const client = new GoTrueClient({
      url: issuer,
      headers: { apikey: publishableKey },
      storageKey: clientKey,
      storage: {
        getItem: (key) => {
          if (ended.signal.aborted) return null;
          if (key !== clientKey) return own.getItem(named(key));
          const session = stored();
          return session && JSON.stringify(session);
        },
        setItem: (key, value) => {
          if (ended.signal.aborted) return;
          if (key === clientKey) store(JSON.parse(value));
          else own.setItem(named(key), value);
        },
        removeItem: (key) => {
          if (ended.signal.aborted) return;
          if (key !== clientKey) return own.removeItem(named(key));
          const session = stored();
          if (own.getItem(KEY) !== null) removeFrom(own);
          else if (session) removeFrom(shared, "session_expired");
          // The library also gives up when Supabase was only too busy to renew it.
          endUnused(session);
        },
      },
      detectSessionInUrl: false,
      fetch: async (input, init) => {
        const stop = new AbortController();
        const giveUp = () => stop.abort();
        ended.signal.addEventListener("abort", giveUp);
        try {
          ended.signal.throwIfAborted();
          return await answer(input, init, stop);
        } catch (error) {
          // The library would try a failed renewal again for half a minute.
          if (ended.signal.aborted) return noSession();
          throw error;
        } finally {
          ended.signal.removeEventListener("abort", giveUp);
        }
      },
    });
    client.onAuthStateChange((event) => {
      if (event === "SIGNED_OUT" && !ended.signal.aborted && shownId)
        forget("session_expired");
    });
    return {
      client,
      end() {
        ended.abort();
        void client.dispose();
      },
    };
  }

  function inShared() {
    const session = parse(shared.getItem(KEY));
    return idOf(session) ? session : null;
  }

  /** When a session was last used: a shared one in any tab, this tab's own in it. */
  const lastUsed = (where: Storage) => Number(where.getItem(ACTIVITY_KEY));

  /** How long until it ends for not being used. Zero or less once it is too late. */
  function timeLeft(where: Storage) {
    const ago = Date.now() - lastUsed(where);
    // A time in the future says nothing, as when the clock was turned back.
    return ago > -60_000 ? IDLE_LIMIT_MS - ago : 0;
  }

  function noteUse(where: Storage) {
    where.setItem(ACTIVITY_KEY, String(Date.now()));
  }

  /** Other tabs hear the reason, which is not kept. */
  function removeFrom(where: Storage, reason?: SignedOutReason) {
    if (reason && where === shared)
      shared.setItem(KEY, JSON.stringify({ reason }));
    where.removeItem(KEY);
    where.removeItem(ACTIVITY_KEY);
  }

  /** The session this tab may use. Never one that another tab has replaced or ended. */
  function stored(): StoredSession | null {
    const unfinished = parse(own.getItem(KEY));
    const session = unfinished ?? inShared();
    const id = idOf(session);
    if (!id || over.has(id) || (shownId && shownId !== id)) return null;
    return timeLeft(unfinished ? own : shared) > 0 ? session : null;
  }

  function store(session: StoredSession) {
    // Runs once this function is done.
    queueMicrotask(tokensStored);
    const id = idOf(session);
    if (!id || over.has(id)) return;
    const before = inShared();
    const known = idOf(before) === id;
    // This tab was paused, and others have changed the tokens since.
    if (known && issuedAt(before) > issuedAt(session)) return;
    const unfinished = idOf(parse(own.getItem(KEY))) === id;
    if (unfinished && !known && timeLeft(own) <= 0) {
      // The computer slept before the answer came.
      forget("inactive");
      endUnused(session);
    } else if (isFull(session)) {
      // Another tab has ended or replaced it.
      if (!known && !unfinished) return;
      if (!known) noteUse(shared);
      shared.setItem(KEY, JSON.stringify(session));
      removeFrom(own);
      endUnused(before);
    } else if (known) {
      // Supabase took a finished session back to the first level.
      shownId = id;
      forget("session_expired");
      endUnused(session);
    } else {
      if (!unfinished) noteUse(own);
      own.setItem(KEY, JSON.stringify(session));
    }
  }

  /** The answer to a renewal that another tab has done, or that came too late. */
  function alreadyRenewed(body: string) {
    checkActivity();
    const session = stored();
    if (!session) return noSession();
    const { refresh_token } = JSON.parse(body);
    return refresh_token === session.refresh_token
      ? null
      : Response.json(session);
  }

  function clear(reason?: SignedOutReason) {
    connection.end();
    emailVerified = false;
    endedBecause = null;
    removeFrom(own);
    if (shownId) {
      over.add(shownId);
      // Tabs from before RKI-206 can't show the newest reason, and say this instead.
      const told = reason === "no_access" ? "session_expired" : reason;
      if (idOf(inShared()) === shownId) removeFrom(shared, told);
    }
    shownId = null;
    if (unconfirmed) keepTrying(unconfirmed);
    unconfirmed = null;
    connection = connect();
  }

  /** Forgets the session at once, without waiting for any server. */
  function forget(reason?: SignedOutReason) {
    generation += 1;
    retryAction = null;
    clear(reason);
    // That someone signed out is said once the server has confirmed it.
    emit({
      ...LOADING,
      flow: signedOut(reason === "user_signed_out" ? undefined : reason),
    });
  }

  async function run(
    pendingAction: Exclude<AuthPendingAction, null>,
    work: (auth: GoTrueClient) => Promise<Partial<SessionSnapshot>>,
  ) {
    const mine = ++generation;
    retryAction = null;
    emit({ pendingAction, error: null, statusMessage: null });
    let result: Partial<SessionSnapshot>;
    let failed = false;
    try {
      result = await work(connection.client);
    } catch (error) {
      failed = true;
      result =
        error instanceof PageLeft
          ? {}
          : { error: { ...describe(error), during: pendingAction } };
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
  async function resume(auth: GoTrueClient): Promise<Partial<SessionSnapshot>> {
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
          codeStatus: "active",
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
  async function enroll(auth: GoTrueClient): Promise<AuthenticatorSetup> {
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
  async function matches(
    auth: GoTrueClient,
    code: string,
    factors: { id: string }[],
  ) {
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
  function manage<T>(
    work: (auth: GoTrueClient) => Promise<T>,
  ): Promise<Outcome<T>> {
    const { sessionId } = snapshot;
    const check = () => {
      checkActivity();
      if (!sessionId || sessionId !== snapshot.sessionId)
        throw new SessionProblem("Your session ended. Sign in again.");
    };
    const change = lastChange.then(async (): Promise<Outcome<T>> => {
      try {
        check();
        const value = await work(connection.client);
        check();
        return { value };
      } catch (error) {
        return { problem: describe(error).message };
      }
    });
    lastChange = change;
    return change;
  }

  /** The library without any storage, for a session that no tab may see. */
  const apart = () =>
    new GoTrueClient({
      url: issuer,
      headers: { apikey: publishableKey },
      storageKey: `${KEY}-${crypto.randomUUID()}`,
      persistSession: false,
      autoRefreshToken: false,
      detectSessionInUrl: false,
      skipAutoInitialize: true,
      fetch: (input, init) => timedFetch(input, init),
    });

  /**
   * Ends a session that this tab has already forgotten. Resolves when the server
   * confirms, also if the session was already gone. Can be repeated.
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
        const { data, error } = await apart().refreshSession({ refresh_token });
        if (isGone(error)) return;
        if (!data.session) throw error;
        ({ access_token, refresh_token } = data.session);
        status = await send();
      }
      if (status !== 204) throw new Error("Not confirmed");
    };
  }

  /** Nobody waits for the answer, or hears that it failed. */
  function keepTrying(end: () => Promise<unknown>) {
    const waits = [...END_AGAIN_MS];
    const attempt = () =>
      void end().catch(() => {
        const wait = waits.shift();
        if (wait) setTimeout(attempt, wait);
      });
    attempt();
  }

  /** Ends a session that no tab will use again. */
  function endUnused(session: StoredSession | null) {
    if (!session) return;
    const end = ending(session);
    // A duplicated tab can finish an unfinished one before the next attempt.
    keepTrying(async () => idOf(session) !== idOf(inShared()) && end());
  }

  /**
   * Once this is turned on at Supabase, it sends no code and begins no passkey sign-in
   * without it. See ADR 0060.
   */
  async function provePerson() {
    if (!turnstileSiteKey) return undefined;
    const mine = generation;
    const say = (statusMessage: string | null) =>
      mine === generation && emit({ statusMessage });
    try {
      return await robotCheck(turnstileSiteKey, () =>
        say("Confirm that you are not a robot to go on."),
      );
    } catch (error) {
      if (error instanceof PageLeft) throw error;
      throw new SessionProblem(
        "We could not check that you are not a robot. Check your connection and any content blocker, then try again.",
      );
    } finally {
      say(null);
    }
  }

  async function sendCode(auth: GoTrueClient, email: string) {
    const { error } = await auth.signInWithOtp({
      email,
      options: { shouldCreateUser: false, captchaToken: await provePerson() },
    });
    // An unknown address must look the same as a known one, and only a known one can
    // be asked for too often.
    if (
      error &&
      error.code !== "otp_disabled" &&
      error.code !== "over_email_send_rate_limit"
    )
      throw error;
    return { sentAt: Date.now(), codeStatus: "active" as const };
  }

  let connection = connect();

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
    if (over.has(idOf(session) ?? "")) {
      // An answer that was late in another tab stored it again.
      removeFrom(shared);
      session = null;
    }
    const { sessionId } = snapshot;
    if (session && timeLeft(shared) <= 0) {
      if (idOf(session) === sessionId) forget("inactive");
      else removeFrom(shared, "inactive");
      endUnused(session);
    } else if (session && idOf(session) !== sessionId) {
      if (idOf(session) !== tried) follow(session);
    } else if (session) {
      const signOutAt =
        timeLeft(shared) <= WARNING_MS
          ? lastUsed(shared) + IDLE_LIMIT_MS
          : null;
      if (signOutAt !== snapshot.signOutAt) emit({ signOutAt });
    } else if (sessionId) {
      // Another tab says why, but a page the browser had put away does not hear it.
      forget(endedBecause ?? "session_expired");
    } else if (shownId && timeLeft(own) <= 0) {
      // Half a sign-in opens nothing, but a setup key can be on the screen.
      const unfinished = parse(own.getItem(KEY));
      forget("inactive");
      endUnused(unfinished);
    }
  }

  /** Notes that someone is using the page, unless they came back too late. */
  function noteInput() {
    checkActivity();
    // Once the warning shows, only its button counts.
    if (!shownId || snapshot.signOutAt) return;
    const where = snapshot.sessionId ? shared : own;
    if (Date.now() - lastUsed(where) >= NOTE_EVERY_MS) noteUse(where);
  }

  if (typeof window !== "undefined") {
    window.addEventListener("storage", ({ key, oldValue, newValue }) => {
      if (key === KEY) {
        const before = idOf(parse(oldValue));
        const next = parse(newValue) as { reason?: SignedOutReason } | null;
        if (before && before !== idOf(parse(newValue))) over.add(before);
        if (next?.reason) endedBecause = heard(next.reason);
      }
      checkActivity();
    });
    window.addEventListener("pageshow", () => {
      checkActivity();
      // The browser can bring back an old page with a setup key still on it.
      if (shownId && !stored()) forget("session_expired");
    });
    window.addEventListener("visibilitychange", checkActivity);
    for (const input of ["pointerdown", "keydown", "wheel", "click", "input"])
      window.addEventListener(input, noteInput, {
        capture: true,
        passive: true,
      });
    setInterval(checkActivity, 1_000);
  }

  async function start() {
    const mine = generation;
    const auth = connection.client;
    const full = inShared();
    const left = parse(own.getItem(KEY));
    const idle =
      (full && timeLeft(shared) <= 0) || (left && !full && timeLeft(own) <= 0);
    if (full && idle) {
      removeFrom(shared, "inactive");
      endUnused(full);
    }
    // A finished sign-in goes first. Before RKI-128 it was kept here.
    if (left && (inShared() || isFull(left) || timeLeft(own) <= 0)) {
      removeFrom(own);
      endUnused(left);
    }
    if (idle && !stored()) return emit({ flow: signedOut("inactive") });
    tried = idOf(inShared());
    const wasStored = stored() !== null;
    let next: Partial<SessionSnapshot>;
    try {
      // Refreshes a session that is about to expire.
      unwrap(await auth.getSession());
      next =
        wasStored && !stored()
          ? { flow: signedOut("session_expired") }
          : await resume(auth);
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

  /** Ends the session, and shows `done` only once the server has confirmed it. */
  async function leave(done: AuthFlowState) {
    // Whatever this browser is signed in with, also if another tab replaced it.
    const unfinished = parse(own.getItem(KEY));
    const session = inShared() ?? unfinished;
    shownId = idOf(session) ?? shownId;
    forget("user_signed_out");
    if (idOf(session) !== idOf(unfinished)) endUnused(unfinished);
    if (!session) return emit({ flow: done });
    const confirm = ending(session);
    unconfirmed = confirm;
    await run("signing_out", async () => {
      try {
        await confirm();
        if (unconfirmed === confirm) unconfirmed = null;
        return { flow: done };
      } catch {
        throw new SessionProblem(
          "You are signed out in this browser, but the server did not confirm that the session ended. Retry before you leave this page.",
        );
      }
    });
  }

  const signOut = () => leave(signedOut("user_signed_out"));
  const end = () => leave(signedOut());

  /**
   * Signs in with a passkey. Supabase opens the session, and our API checks the same
   * answer of the device again before any tab may use it.
   */
  async function usePasskey() {
    // This takes the place of the button that would try a failed sign-out again.
    if (unconfirmed) keepTrying(unconfirmed);
    unconfirmed = null;
    await run("using_passkey", async () => {
      const mine = generation;
      const asking = new AbortController();
      stopAsking = () => asking.abort();
      const { passkey } = apart();
      const captchaToken = await provePerson();
      // The person may have begun with an email instead.
      if (mine !== generation) return {};
      const { challenge_id: challengeId, options } = unwrap(
        await passkey.startAuthentication({ options: { captchaToken } }),
      );
      const credential = await askForPasskey(options, asking.signal);
      if (mine !== generation) return {};
      const unknown = {
        error: {
          kind: "transient" as const,
          message: UNKNOWN_PASSKEY,
          canRetry: false,
        },
      };
      const verified = await passkey.verifyAuthentication({
        challengeId,
        credential,
      });
      // Its answer when the passkey was removed there, but not on the device.
      if (verified.error?.code === "webauthn_verification_failed")
        return unknown;
      const { session } = unwrap(verified);
      if (!session) throw new Error("No session");
      let status = 0;
      try {
        const { response } = await api.POST("/v1/auth/passkey", {
          ...request(session.access_token),
          body: {
            credential_id: credential.id,
            authenticator_data: credential.response.authenticatorData,
            client_data: credential.response.clientDataJSON,
            signature: credential.response.signature,
          },
        });
        status = response.status;
      } finally {
        if (status !== 204 || mine !== generation) endUnused(session);
      }
      if (status === 401) return unknown;
      if (status !== 204) throw new Error("Not available");
      if (mine !== generation) return {};
      const before = inShared();
      noteUse(shared);
      shared.setItem(KEY, JSON.stringify(session));
      endUnused(before);
      follow(session);
      return {};
    });
  }

  return {
    signOut,
    usePasskey,

    /** For a prompt that is gone or hidden. An answer that still comes opens nothing. */
    cancelPasskey() {
      if (snapshot.pendingAction !== "using_passkey") return;
      generation += 1;
      stopAsking();
      emit({
        pendingAction: null,
        error: { ...CANCELED },
        statusMessage: null,
      });
    },

    /** Whether a passkey can't be added before the person has signed in again. */
    hasJustSetUp: () => hasJustSetUp(inShared()),

    /** Whether the person entered both codes, although a passkey would do. */
    usedCodes: () => {
      const session = inShared();
      return session !== null && !byPasskey(session);
    },

    /** The button of the warning. It can't bring back a session that has ended. */
    stay() {
      checkActivity();
      if (!snapshot.sessionId) return;
      noteUse(shared);
      checkActivity();
    },

    getSnapshot: () => snapshot,

    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },

    async signIn({ email }: AuthSignInInput) {
      // One that could not be restored must not mix with the new sign-in.
      const left = [inShared(), parse(own.getItem(KEY))];
      shownId ??= idOf(left[0]);
      clear();
      left.forEach(endUnused);
      await run("signing_in", async (auth) => ({
        flow: {
          step: "verification_required",
          email,
          ...(await sendCode(auth, email)),
          resendCount: 0,
        },
      }));
    },

    async resendCode() {
      const { flow } = snapshot;
      if (flow?.step !== "verification_required") return;
      await run("resending_verification", async (auth) => ({
        flow: {
          ...flow,
          ...(await sendCode(auth, flow.email)),
          resendCount: flow.resendCount + 1,
        },
      }));
    },

    async verifyEmail(token: string) {
      const { flow } = snapshot;
      if (flow?.step !== "verification_required") return;
      const { email, sentAt } = flow;
      emit({ flow: { ...flow, codeStatus: "active" } });
      await run("confirming_verification", async (auth) => {
        // The code works once. Trying again continues from the session it opened.
        if (!emailVerified) {
          const { error } = await auth.verifyOtp({
            email,
            token,
            type: "email",
          });
          if (error?.code === "otp_expired") {
            const old = Date.now() - sentAt >= EMAIL_CODE_LASTS_MS;
            return {
              flow: { ...flow, codeStatus: old ? "expired" : "invalid" },
            };
          }
          if (error) throw error;
        }
        // The person may have gone back meanwhile, and asked for another code.
        if (auth === connection.client) emailVerified = true;
        return resume(auth);
      });
    },

    async verifyMfa(code: string) {
      const { flow } = snapshot;
      if (flow?.step !== "mfa_challenge") return;
      emit({ flow: { ...flow, codeStatus: "active" } });
      await run("verifying_mfa", async (auth) => {
        const { totp } = unwrap(await auth.mfa.listFactors());
        if (await matches(auth, code, totp)) return resume(auth);
        return { flow: { ...flow, codeStatus: "invalid" } };
      });
    },

    /** Shows a new QR code and key, replacing any from an unfinished setup. */
    async startSetup() {
      const { flow } = snapshot;
      if (flow?.step !== "authenticator_setup") return;
      await run("starting_setup", async (auth) => {
        const { totp } = unwrap(await auth.mfa.listFactors());
        if (totp.length) return resume(auth);
        return {
          flow: { ...flow, setup: await enroll(auth), codeStatus: "active" },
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
      await run("verifying_mfa", async (auth) => {
        const { all, totp } = unwrap(await auth.mfa.listFactors());
        // Another tab may have finished first. Then this is a normal sign-in.
        if (totp.length) return resume(auth);
        if (!all.some((factor) => factor.id === id))
          return {
            flow: { ...flow, setup: await enroll(auth), codeStatus: "active" },
            error: {
              kind: "expired_challenge",
              message:
                "That setup is no longer valid. Remove it from your app and scan the new code.",
              canRetry: false,
            },
          };
        if (await matches(auth, code, [{ id }])) return resume(auth);
        return { flow: { ...flow, codeStatus: "invalid" } };
      });
    },

    /**
     * The authenticators of a signed-in person. Adding and removing need a code
     * from one they have now, so an unattended screen is not enough.
     */
    authenticators: {
      list: () =>
        manage(async (auth): Promise<Authenticator[]> => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          return totp.map(({ id, friendly_name, created_at }) => ({
            id,
            name: friendly_name || "Authenticator",
            addedAt: created_at,
          }));
        }),

      /** Enters a new code, for an API action that accepts only a fresh one. */
      check: (code: string) =>
        manage(async (auth) => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          if (!(await matches(auth, code, totp)))
            throw new SessionProblem(NO_MATCH);
          return true;
        }),

      add: (code: string) =>
        manage(async (auth) => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          if (!(await matches(auth, code, totp)))
            throw new SessionProblem(NO_MATCH);
          return enroll(auth);
        }),

      confirm: (id: string, code: string) =>
        manage(async (auth) => {
          const { all } = unwrap(await auth.mfa.listFactors());
          if (!all.some((factor) => factor.id === id))
            throw new SessionProblem(
              "That setup is no longer valid. Remove it from your app and start again.",
            );
          if (!(await matches(auth, code, [{ id }])))
            throw new SessionProblem(NO_MATCH);
          return true;
        }),

      /** An unfinished one still works for whoever saw its key, so drop it. */
      cancel: (id: string) =>
        manage(async (auth) => {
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
        manage(async (auth) => {
          const { totp } = unwrap(await auth.mfa.listFactors());
          const kept = totp.filter((factor) => factor.id !== id);
          if (!kept.length)
            throw new SessionProblem(
              "Add another authenticator before you remove this one.",
            );
          if (!(await matches(auth, code, kept)))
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

    /**
     * The passkeys as Supabase keeps them. The API has to allow each one too, see
     * session/passkeys.ts.
     */
    passkeys: {
      list: () =>
        manage(async (auth): Promise<Omit<Passkey, "allowed">[]> =>
          unwrap(await auth.passkey.list()).map(
            ({ id, friendly_name, created_at }) => ({
              id,
              name: friendly_name || "Passkey",
              addedAt: created_at,
            }),
          ),
        ),

      /** Needs a code first, because Supabase asks for a session with one. */
      create: () =>
        manage(async (auth) => {
          const { challenge_id: challengeId, options } = unwrap(
            await auth.passkey.startRegistration(),
          );
          let credential;
          try {
            credential = await makePasskey(options);
          } catch (error) {
            const { name } = error as DOMException;
            throw new SessionProblem(
              name === "InvalidStateError"
                ? "This device already has a passkey for aadaa."
                : "No passkey was made. Try again when you are ready.",
            );
          }
          return unwrap(
            await auth.passkey.verifyRegistration({
              challengeId,
              credential:
                credential as VerifyPasskeyRegistrationParams["credential"],
            }),
          ).id;
        }),

      remove: (passkeyId: string) =>
        manage(async (auth) => {
          const { error } = await auth.passkey.delete({ passkeyId });
          if (error && error.status !== 404) throw error;
          return true;
        }),
    },

    /** Ends the session without a word, for a page that says something else. */
    end,

    /** After the email step there is a session, so leaving must end it. */
    back: () => (stored() ? end() : forget()),

    /** For leaving the page that said it. Coming back is a visit like any other. */
    forgetSignOut() {
      const { flow } = snapshot;
      if (flow?.step === "signed_out" && flow.reason === "user_signed_out")
        emit({ flow: signedOut() });
    },

    retry: async () => retryAction?.(),

    /** Calls the API as this session. Rejects if the session ends meanwhile. */
    async call<T extends { response: Response; error?: unknown }>(
      send: (api: Api, options: ReturnType<typeof request>) => Promise<T>,
    ): Promise<T> {
      // Read first, because the check can open the next person's session.
      const { sessionId } = snapshot;
      checkActivity();
      const auth = connection.client;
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
        const { detail } = (result.error ?? {}) as { detail?: unknown };
        forget(detail === "No access yet" ? "no_access" : "session_expired");
        // It can still be open at Supabase, for someone the API does not know.
        endUnused(session);
        throw new Error("Session ended");
      }
      return result;
    },
  };
}

export type Session = ReturnType<typeof createSession>;
