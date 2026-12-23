export type MfaMethod = "authenticator" | "recovery_code";

export type MfaChallengeStatus = "active" | "invalid" | "expired";

export type SignedOutReason = "user_signed_out" | "session_expired";

export interface AuthPreviewUser {
  /** Synthetic display name (never real user data). */
  displayName: string;
  /** Synthetic RFC 2606 .test email address. */
  email: string;
  /** Synthetic owner label illustrating tenant-isolation boundary copy. */
  workspaceLabel: string;
}

export type AuthFlowState =
  | {
      step: "signed_out";
      reason?: SignedOutReason;
    }
  | {
      step: "verification_required";
      email: string;
      sentAtLabel: string;
      resendCount: number;
    }
  | {
      step: "mfa_challenge";
      email: string;
      method: MfaMethod;
      challengeStatus: MfaChallengeStatus;
      attemptsRemaining?: number;
      expiresAtLabel?: string;
    }
  | {
      step: "authenticated";
      user: AuthPreviewUser;
      verifiedAtLabel: string;
      mfaVerifiedLabel: string;
    };

export type AuthPendingAction =
  | "signing_in"
  | "resending_verification"
  | "confirming_verification"
  | "verifying_mfa"
  | "refreshing_challenge"
  | "signing_out"
  | null;

export type AuthErrorKind =
  "transient" | "invalid_code" | "expired_challenge" | "rate_limited";

export interface AuthErrorState {
  kind: AuthErrorKind;
  message: string;
  canRetry: boolean;
}

export interface AuthSignInInput {
  /** Synthetic demo email entered in the preview form. */
  email: string;
}

export interface AuthMfaInput {
  /** Synthetic authenticator or recovery code entered in the preview form. */
  code: string;
  method: MfaMethod;
}

export interface AuthPanelCallbacks {
  onSignIn?: (input: AuthSignInInput) => void | Promise<void>;
  onEmailChange?: (email: string) => void;
  onResendVerification?: () => void | Promise<void>;
  onConfirmVerification?: () => void | Promise<void>;
  onVerifyMfa?: (input: AuthMfaInput) => void | Promise<void>;
  onMfaCodeChange?: (code: string) => void;
  onSwitchMfaMethod?: (method: MfaMethod) => void;
  onRequestNewChallenge?: () => void | Promise<void>;
  onRetry?: () => void | Promise<void>;
  onBackToSignIn?: () => void;
  onSignOut?: () => void | Promise<void>;
  onCancelSignOut?: () => void;
}

export type AuthFieldValidationResult =
  { ok: true; value: string } | { ok: false; error: string };
