export type MfaMethod = "authenticator" | "recovery_code";

export type MfaChallengeStatus = "active" | "invalid" | "expired";

export type SignedOutReason =
  /** Asked for in this tab, and confirmed. */
  | "user_signed_out"
  /** Another tab of this browser signed out. Only that one hears of a failure. */
  | "signed_out_elsewhere"
  | "session_expired"
  | "inactive"
  | "no_access";

export interface AuthPreviewUser {
  /** Synthetic display name (never real user data). Preview only. */
  displayName?: string;
  email: string;
  /** Synthetic owner label illustrating tenant-isolation boundary copy. */
  workspaceLabel?: string;
}

/** What an authenticator app needs. Shown once, and never stored. */
export interface AuthenticatorSetup {
  id: string;
  /** An SVG image as a data address. */
  qrCode: string;
  secret: string;
  uri: string;
}

export interface Authenticator {
  id: string;
  name: string;
  /** ISO time. */
  addedAt: string;
}

export interface Passkey {
  id: string;
  /** Such as iCloud Keychain. */
  name: string;
  /** ISO time. */
  addedAt: string;
  /** Whether it can open the data. One that was not finished can't. */
  allowed: boolean;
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
      /** Live only. The account has no authenticator app yet. */
      step: "authenticator_setup";
      email: string;
      /** Null until the person asks for it. */
      setup: AuthenticatorSetup | null;
      codeStatus: "active" | "invalid";
    }
  | {
      step: "authenticated";
      user: AuthPreviewUser;
      verifiedAtLabel?: string;
      mfaVerifiedLabel?: string;
    };

export type AuthPendingAction =
  | "signing_in"
  | "using_passkey"
  | "resending_verification"
  | "confirming_verification"
  | "starting_setup"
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
  email: string;
}

export interface AuthMfaInput {
  code: string;
  method: MfaMethod;
}

export interface AuthPanelCallbacks {
  onSignIn?: (input: AuthSignInInput) => void | Promise<void>;
  /** Only where passkeys are on and the browser knows them. */
  onUsePasskey?: () => void | Promise<void>;
  onEmailChange?: (email: string) => void;
  onResendVerification?: () => void | Promise<void>;
  /** Preview only. The live panel asks for the emailed code instead. */
  onConfirmVerification?: () => void | Promise<void>;
  onVerifyEmailCode?: (code: string) => void | Promise<void>;
  onStartSetup?: () => void | Promise<void>;
  onConfirmSetup?: (code: string) => void | Promise<void>;
  onVerifyMfa?: (input: AuthMfaInput) => void | Promise<void>;
  onMfaCodeChange?: (code: string) => void;
  onSwitchMfaMethod?: (method: MfaMethod) => void;
  onRequestNewChallenge?: () => void | Promise<void>;
  onRetry?: () => void | Promise<void>;
  onBackToSignIn?: () => void;
  onSignOut?: () => void | Promise<void>;
}

export type AuthFieldValidationResult =
  { ok: true; value: string } | { ok: false; error: string };
