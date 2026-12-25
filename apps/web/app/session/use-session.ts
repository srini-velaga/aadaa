"use client";

import { useCallback, useSyncExternalStore } from "react";
import type { SignInConfig } from "./config";
import type { Session } from "./session";
import { LOADING, UNAVAILABLE } from "./snapshot";

let shared: Session | null = null;
let unavailable = false;
let opening: Promise<Session> | null = null;
let report: ((error: unknown) => void) | null = null;
/** Errors from before the session was loaded. */
const early: unknown[] = [];

/**
 * One session object for the whole tab. Pages must not create their own. Loaded on
 * demand, so the demo never downloads the sign-in code.
 */
function open(config: SignInConfig) {
  opening ??= Promise.all([import("./session"), import("./watch-errors")]).then(
    ([{ createSession }, { watchErrors }]) => {
      shared = createSession(config, {
        own: window.sessionStorage,
        shared: window.localStorage,
        origin: window.location.origin,
      });
      report = watchErrors(shared);
      early.splice(0).forEach(report);
      return shared;
    },
  );
  return opening;
}

/** Ends a stored session that was not used for too long, on a page without one. */
export function endStoredSession(config: SignInConfig) {
  open(config).catch(() => {});
}

/** Tells the API about an error that took the place of a page. */
export function reportError(error: unknown) {
  if (report) report(error);
  else early.push(error);
}

const getSnapshot = () =>
  shared?.getSnapshot() ?? (unavailable ? UNAVAILABLE : LOADING);

export function useSession({ issuer, publishableKey }: SignInConfig) {
  const subscribe = useCallback(
    (listener: () => void) => {
      let stop: (() => void) | null = null;
      let mounted = true;
      open({ issuer, publishableKey }).then(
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
    [issuer, publishableKey],
  );
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, () => LOADING);
  // Null until a stored session has been looked for.
  return { snapshot, session: snapshot.flow ? shared : null };
}
