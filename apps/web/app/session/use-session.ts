"use client";

import { useCallback, useSyncExternalStore } from "react";
import type { SignInServer } from "./config";
import type { Session } from "./session";
import { LOADING, UNAVAILABLE } from "./snapshot";

let shared: Session | null = null;
let unavailable = false;
let opening: Promise<Session> | null = null;
let report: ((error: unknown, pathname: string) => void) | null = null;
/** Errors from before they could be reported, each with the page it happened on. */
const early: [error: unknown, pathname: string][] = [];

/** Whoever signs in later was not there when they happened. */
function forgetIfSignedOut() {
  const now = shared?.getSnapshot();
  if (now?.flow && !now.sessionId) early.length = 0;
}

/**
 * One session object for the whole tab. Pages must not create their own. Loaded on
 * demand, so the demo never downloads the sign-in code.
 */
function open(config: SignInServer) {
  if (opening) return opening;
  opening = import("./session").then(({ createSession }) => {
    shared = createSession(config, {
      own: window.sessionStorage,
      shared: window.localStorage,
      origin: window.location.origin,
    });
    forgetIfSignedOut();
    shared.subscribe(forgetIfSignedOut);
    return shared;
  });
  // Signing in neither needs this nor waits for it.
  Promise.all([opening, import("./watch-errors")])
    .then(([session, { watchErrors }]) => {
      report = watchErrors(session);
      for (const [error, pathname] of early.splice(0)) report(error, pathname);
    })
    .catch(() => {});
  return opening;
}

/** Ends a stored session that was not used for too long, on a page without one. */
export function endStoredSession(config: SignInServer) {
  open(config).catch(() => {});
}

/** Tells the API about an error that took the place of a page. */
export function reportError(error: unknown) {
  const { pathname } = window.location;
  if (report) return report(error, pathname);
  early.push([error, pathname]);
  forgetIfSignedOut();
}

const getSnapshot = () =>
  shared?.getSnapshot() ?? (unavailable ? UNAVAILABLE : LOADING);

export function useSession({
  issuer,
  publishableKey,
  turnstileSiteKey,
}: SignInServer) {
  // Not left to the effect, which never runs if the app around the page can't be drawn.
  // That error would then be reported nowhere.
  if (typeof window !== "undefined")
    open({ issuer, publishableKey, turnstileSiteKey }).catch(() => {});
  const subscribe = useCallback(
    (listener: () => void) => {
      let stop: (() => void) | null = null;
      let mounted = true;
      open({ issuer, publishableKey, turnstileSiteKey }).then(
        (session) => {
          if (!mounted) return;
          stop = session.subscribe(listener);
          listener();
        },
        () => {
          unavailable = true;
          if (mounted) listener();
        },
      );
      return () => {
        mounted = false;
        stop?.();
      };
    },
    [issuer, publishableKey, turnstileSiteKey],
  );
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, () => LOADING);
  // Null until a stored session has been looked for.
  return { snapshot, session: snapshot.flow ? shared : null };
}
