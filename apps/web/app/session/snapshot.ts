import type {
  AuthErrorState,
  AuthFlowState,
  AuthPendingAction,
} from "../components/auth/auth.types";

export interface SessionSnapshot {
  /** Null until the browser has looked for a stored session. */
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
