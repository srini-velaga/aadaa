/** A refused code is entered again. An expired one needs a new email. */
export type CodeStatus = "active" | "invalid" | "expired";

export type SignedOutReason =
  /** Asked for in this tab, and confirmed. */
  | "user_signed_out"
  /** Another tab of this browser signed out. Only that one hears of a failure. */
  | "signed_out_elsewhere"
  | "session_expired"
  | "inactive"
  | "no_access";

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
      /** In milliseconds. */
      sentAt: number;
      codeStatus: CodeStatus;
      resendCount: number;
    }
  | {
      step: "mfa_challenge";
      email: string;
      codeStatus: Exclude<CodeStatus, "expired">;
    }
  | {
      /** The account has no authenticator app yet. */
      step: "authenticator_setup";
      email: string;
      /** Null until the person asks for it. */
      setup: AuthenticatorSetup | null;
      codeStatus: Exclude<CodeStatus, "expired">;
    }
  | {
      step: "authenticated";
      user: { email: string };
    };

export type AuthPendingAction =
  | "signing_in"
  | "using_passkey"
  | "resending_verification"
  | "confirming_verification"
  | "starting_setup"
  | "verifying_mfa"
  | "signing_out"
  | null;

export interface AuthErrorState {
  kind: "transient" | "canceled" | "expired_challenge" | "rate_limited";
  message: string;
  canRetry: boolean;
  /** What was asked for. Without it, the page could not even start. */
  during?: Exclude<AuthPendingAction, null>;
}

export interface AuthSignInInput {
  email: string;
}

export interface AuthPanelCallbacks {
  onSignIn: (input: AuthSignInInput) => void;
  /** Only where passkeys are on and the browser knows them. */
  onUsePasskey?: () => void;
  onCancelPasskey: () => void;
  onResendCode: () => void;
  onVerifyEmailCode: (code: string) => void;
  onStartSetup: () => void;
  onConfirmSetup: (code: string) => void;
  onVerifyMfa: (code: string) => void;
  onRetry: () => void;
  /** Gives the sign-in up, also half-way. */
  onBack: () => void;
  onSignOut: () => void;
}

export type AuthFieldValidationResult =
  { ok: true; value: string } | { ok: false; error: string };
