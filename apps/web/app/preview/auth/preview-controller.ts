import {
  DEMO_EMAIL,
  DEMO_MFA_CODE,
  DEMO_RECOVERY_CODE,
  syntheticAuthenticatedState,
  syntheticMfaActiveState,
  syntheticMfaExpiredState,
  syntheticMfaInvalidState,
  syntheticPreviewUser,
  syntheticSignedOutAfterSignOutState,
  syntheticSignedOutState,
  syntheticTransientError,
  syntheticVerificationRequiredState,
  type AuthErrorState,
  type AuthFlowState,
  type AuthMfaInput,
  type AuthPendingAction,
  type AuthSignInInput,
  type MfaMethod,
} from "../../components/auth";

export const SIMULATED_DELAY_MS = 1100;

export type ScenarioId =
  | "signed_out"
  | "verification_required"
  | "mfa_active"
  | "mfa_invalid"
  | "mfa_expired"
  | "error_retry"
  | "authenticated"
  | "sign_out_dialog"
  | "after_sign_out";

export const SCENARIO_PRESETS: Array<{ id: ScenarioId; label: string }> = [
  { id: "signed_out", label: "Signed out" },
  { id: "verification_required", label: "Verify identity" },
  { id: "mfa_active", label: "MFA challenge" },
  { id: "mfa_invalid", label: "Invalid code" },
  { id: "mfa_expired", label: "Expired code" },
  { id: "error_retry", label: "Error / retry" },
  { id: "authenticated", label: "Signed in" },
  { id: "sign_out_dialog", label: "Sign-out dialog" },
  { id: "after_sign_out", label: "After sign-out" },
];

export interface AuthPreviewSnapshot {
  flowState: AuthFlowState;
  pendingAction: AuthPendingAction;
  error: AuthErrorState | null;
  statusMessage: string | null;
  simulateDelay: boolean;
  simulateNextError: boolean;
  panelKey: number;
  initialEmail: string;
  initialCode: string;
  initialSignOutDialogOpen: boolean;
  activeScenario: ScenarioId;
}

export interface AuthPreviewControllerOptions {
  delay?: (ms: number) => Promise<void>;
}

function defaultDelay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

function createInitialSnapshot(): AuthPreviewSnapshot {
  return {
    flowState: syntheticSignedOutState,
    pendingAction: null,
    error: null,
    statusMessage: null,
    simulateDelay: false,
    simulateNextError: false,
    panelKey: 0,
    initialEmail: "",
    initialCode: "",
    initialSignOutDialogOpen: false,
    activeScenario: "signed_out",
  };
}

/**
 * Pure in-memory coordinator for the standalone RKI-30 auth preview.
 * Uses a monotonic generation counter so reset/scenario switches cancel stale
 * async callbacks, and owns toggle flags synchronously with no React effect lag.
 */
export function createAuthPreviewController(
  options: AuthPreviewControllerOptions = {},
) {
  const delay = options.delay ?? defaultDelay;
  const listeners = new Set<() => void>();

  let snapshot: AuthPreviewSnapshot = createInitialSnapshot();
  let generation = 0;
  let retryAction: (() => Promise<void>) | null = null;
  let retrySource:
    | "sign_in"
    | "resend_verification"
    | "confirm_verification"
    | "verify_mfa"
    | "request_new_challenge"
    | "sign_out"
    | null = null;

  function clearRetry() {
    retryAction = null;
    retrySource = null;
  }

  function clearRetryFor(source: Exclude<typeof retrySource, null>) {
    if (retrySource !== source) return;
    clearRetry();
    if (snapshot.error) {
      emit({ error: null });
    }
  }

  function emit(patch: Partial<AuthPreviewSnapshot>) {
    snapshot = { ...snapshot, ...patch };
    for (const listener of listeners) {
      listener();
    }
  }

  async function maybeDelay() {
    if (snapshot.simulateDelay) {
      await delay(SIMULATED_DELAY_MS);
    }
  }

  function consumeSimulatedError(actionName: string): boolean {
    if (!snapshot.simulateNextError) return false;
    emit({
      simulateNextError: false,
      error: {
        kind: "transient",
        message: `Simulated error while ${actionName}. Toggle cleared so Retry succeeds.`,
        canRetry: true,
      },
    });
    return true;
  }

  function applyScenario(scenario: ScenarioId) {
    generation += 1;
    clearRetry();

    let flowState: AuthFlowState = syntheticSignedOutState;
    let initialEmail = "";
    let initialCode = "";
    let initialSignOutDialogOpen = false;
    let error: AuthErrorState | null = null;

    switch (scenario) {
      case "signed_out":
        flowState = syntheticSignedOutState;
        break;
      case "verification_required":
        flowState = syntheticVerificationRequiredState;
        break;
      case "mfa_active":
        flowState = syntheticMfaActiveState;
        break;
      case "mfa_invalid":
        flowState = syntheticMfaInvalidState;
        initialCode = "111111";
        break;
      case "mfa_expired":
        flowState = syntheticMfaExpiredState;
        break;
      case "error_retry":
        flowState = syntheticSignedOutState;
        initialEmail = DEMO_EMAIL;
        error = syntheticTransientError;
        retrySource = "sign_in";
        retryAction = async () => {
          await signIn({ email: DEMO_EMAIL });
        };
        break;
      case "authenticated":
        flowState = syntheticAuthenticatedState;
        break;
      case "sign_out_dialog":
        flowState = syntheticAuthenticatedState;
        initialSignOutDialogOpen = true;
        break;
      case "after_sign_out":
        flowState = syntheticSignedOutAfterSignOutState;
        break;
    }

    emit({
      flowState,
      pendingAction: null,
      statusMessage: null,
      error,
      activeScenario: scenario,
      initialEmail,
      initialCode,
      initialSignOutDialogOpen,
      panelKey: snapshot.panelKey + 1,
    });
  }

  async function signIn(input: AuthSignInInput) {
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "signing_in",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("starting sign-in")) {
      retrySource = "sign_in";
      retryAction = () => signIn(input);
      return;
    }

    clearRetry();
    emit({
      flowState: {
        step: "verification_required",
        email: input.email,
        sentAtLabel: "Just now (synthetic)",
        resendCount: 0,
      },
      statusMessage: "Synthetic verification prompt ready.",
      activeScenario: "verification_required",
    });
  }

  async function resendVerification() {
    const current = snapshot.flowState;
    if (current.step !== "verification_required") return;
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "resending_verification",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("resending verification")) {
      retrySource = "resend_verification";
      retryAction = resendVerification;
      return;
    }

    clearRetry();
    const latest = snapshot.flowState;
    if (latest.step !== "verification_required") return;
    emit({
      flowState: {
        ...latest,
        sentAtLabel: "Just now (resent)",
        resendCount: latest.resendCount + 1,
      },
      statusMessage: "Simulated a fresh verification link.",
    });
  }

  async function confirmVerification() {
    const current = snapshot.flowState;
    if (current.step !== "verification_required") return;
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "confirming_verification",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("checking identity verification")) {
      retrySource = "confirm_verification";
      retryAction = confirmVerification;
      return;
    }

    clearRetry();
    emit({
      flowState: {
        step: "mfa_challenge",
        email: current.email,
        method: "authenticator",
        challengeStatus: "active",
        attemptsRemaining: 3,
        expiresAtLabel: "Expires in 5 min",
      },
      statusMessage: "Identity verified in preview. Complete MFA to continue.",
      activeScenario: "mfa_active",
    });
  }

  async function verifyMfa(input: AuthMfaInput) {
    const current = snapshot.flowState;
    if (current.step !== "mfa_challenge") return;
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "verifying_mfa",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("verifying the MFA code")) {
      retrySource = "verify_mfa";
      retryAction = () => verifyMfa(input);
      return;
    }

    clearRetry();
    const expected =
      input.method === "authenticator" ? DEMO_MFA_CODE : DEMO_RECOVERY_CODE;

    if (input.code !== expected) {
      const remaining = Math.max((current.attemptsRemaining ?? 3) - 1, 0);
      if (remaining === 0) {
        emit({
          flowState: {
            ...current,
            challengeStatus: "expired",
            attemptsRemaining: 0,
            expiresAtLabel: "Expired",
          },
          activeScenario: "mfa_expired",
        });
        return;
      }

      emit({
        flowState: {
          ...current,
          challengeStatus: "invalid",
          attemptsRemaining: remaining,
        },
        activeScenario: "mfa_invalid",
      });
      return;
    }

    emit({
      flowState: {
        step: "authenticated",
        user: {
          ...syntheticPreviewUser,
          email: current.email,
        },
        verifiedAtLabel: "Verified just now (synthetic)",
        mfaVerifiedLabel:
          input.method === "authenticator"
            ? "Authenticator (demo)"
            : "Recovery code (demo)",
      },
      statusMessage: "Multi-factor verification simulated.",
      activeScenario: "authenticated",
    });
  }

  function switchMfaMethod(method: MfaMethod) {
    const current = snapshot.flowState;
    if (retrySource === "verify_mfa") {
      clearRetry();
    }
    emit({
      error: null,
      statusMessage:
        method === "authenticator"
          ? "Switched to 6-digit authenticator code preview."
          : "Switched to recovery code preview.",
      flowState:
        current.step === "mfa_challenge"
          ? {
              ...current,
              method,
              challengeStatus:
                current.challengeStatus === "expired" ? "expired" : "active",
            }
          : current,
    });
  }

  async function requestNewChallenge() {
    const current = snapshot.flowState;
    if (current.step !== "mfa_challenge") return;
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "refreshing_challenge",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("requesting a new challenge")) {
      retrySource = "request_new_challenge";
      retryAction = requestNewChallenge;
      return;
    }

    clearRetry();
    emit({
      flowState: {
        ...current,
        challengeStatus: "active",
        attemptsRemaining: 3,
        expiresAtLabel: "Expires in 5 min",
      },
      statusMessage: "Issued a fresh synthetic MFA challenge.",
      activeScenario: "mfa_active",
    });
  }

  async function retry() {
    const action = retryAction;
    if (!action) {
      emit({ error: null });
      return;
    }
    await action();
  }

  function backToSignIn() {
    generation += 1;
    clearRetry();
    emit({
      pendingAction: null,
      error: null,
      statusMessage: null,
      flowState: syntheticSignedOutState,
      activeScenario: "signed_out",
    });
  }

  async function signOut() {
    const requestGeneration = ++generation;
    emit({
      error: null,
      statusMessage: null,
      pendingAction: "signing_out",
    });
    await maybeDelay();
    if (requestGeneration !== generation) return;
    emit({ pendingAction: null });

    if (consumeSimulatedError("signing out")) {
      retrySource = "sign_out";
      retryAction = signOut;
      return;
    }

    clearRetry();
    emit({
      flowState: syntheticSignedOutAfterSignOutState,
      activeScenario: "after_sign_out",
    });
  }

  function invalidateSignInRetry() {
    if (snapshot.pendingAction === "signing_in") return;
    clearRetryFor("sign_in");
  }

  function cancelSignOut() {
    if (snapshot.pendingAction === "signing_out") return;
    clearRetryFor("sign_out");
  }

  function invalidateMfaRetry() {
    if (snapshot.pendingAction === "verifying_mfa") return;
    clearRetryFor("verify_mfa");
  }

  function setSimulateDelay(value: boolean) {
    emit({ simulateDelay: value });
  }

  function setSimulateNextError(value: boolean) {
    emit({ simulateNextError: value });
  }

  function reset() {
    emit({
      simulateDelay: false,
      simulateNextError: false,
    });
    applyScenario("signed_out");
  }

  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    setSimulateDelay,
    setSimulateNextError,
    applyScenario,
    signIn,
    invalidateSignInRetry,
    resendVerification,
    confirmVerification,
    verifyMfa,
    invalidateMfaRetry,
    switchMfaMethod,
    requestNewChallenge,
    retry,
    backToSignIn,
    signOut,
    cancelSignOut,
    reset,
  };
}
