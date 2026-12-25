import type {
  AuthErrorState,
  AuthFlowState,
  AuthPendingAction,
} from "../components/auth/auth.types";

/** Where the browser tab keeps its session. */
export const SESSION_KEY = "aadaa-session";

export interface SessionSnapshot {
  /** Null until the browser has looked for a stored session, or if it can't. */
  flow: AuthFlowState | null;
  /** Set only after MFA. Private views belong to this one session. */
  sessionId: string | null;
  pendingAction: AuthPendingAction;
  error: AuthErrorState | null;
  statusMessage: string | null;
}

export const LOADING: SessionSnapshot = {
  flow: null,
  sessionId: null,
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
