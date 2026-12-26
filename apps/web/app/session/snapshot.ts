import type {
  AuthErrorState,
  AuthFlowState,
  AuthPendingAction,
} from "../components/auth/auth.types";

/** Where the browser keeps the session. */
export const SESSION_KEY = "aadaa-session";

/** Where it keeps the time when someone last used any tab, in milliseconds. */
export const ACTIVITY_KEY = "aadaa-last-used";

/** The owner chose 30 minutes on 2026-12-25. */
export const IDLE_LIMIT_MS = 30 * 60_000;

export interface SessionSnapshot {
  /** Null until the browser has looked for a stored session, or if it can't. */
  flow: AuthFlowState | null;
  /** Set only after MFA. Private views belong to this one session. */
  sessionId: string | null;
  /** When the session ends unless someone stays. Set only shortly before. */
  signOutAt: number | null;
  pendingAction: AuthPendingAction;
  error: AuthErrorState | null;
  statusMessage: string | null;
}

export const LOADING: SessionSnapshot = {
  flow: null,
  sessionId: null,
  signOutAt: null,
  pendingAction: null,
  error: null,
  statusMessage: null,
};

/** When the sign-in code can't load or the browser blocks storage. */
export const UNAVAILABLE: SessionSnapshot = {
  ...LOADING,
  error: {
    kind: "transient",
    message:
      "Sign-in could not start. Check your connection, and that this browser allows site data.",
    canRetry: true,
  },
};
