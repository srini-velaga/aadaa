import type {
  AuthErrorState,
  AuthFlowState,
  AuthPreviewUser,
} from "./auth.types";

/**
 * Reserved RFC 2606 .test synthetic identity fixtures.
 * Never use real email addresses, tokens, or credentials.
 */
export const DEMO_EMAIL = "alex.mercer@example.test";
export const DEMO_MFA_CODE = "246810";
export const DEMO_RECOVERY_CODE = "FOLIO-2468-1097";

export const syntheticPreviewUser: AuthPreviewUser = {
  displayName: "Alex Mercer",
  email: DEMO_EMAIL,
  workspaceLabel: "Personal ledger (synthetic preview)",
};

export const syntheticSignedOutState: Extract<
  AuthFlowState,
  { step: "signed_out" }
> = {
  step: "signed_out",
};

export const syntheticSignedOutAfterSignOutState: Extract<
  AuthFlowState,
  { step: "signed_out" }
> = {
  step: "signed_out",
  reason: "user_signed_out",
};

export const syntheticVerificationRequiredState: Extract<
  AuthFlowState,
  { step: "verification_required" }
> = {
  step: "verification_required",
  email: DEMO_EMAIL,
  sentAtLabel: "Dec 23, 2026 at 12:25 PM",
  resendCount: 0,
};

export const syntheticMfaActiveState: Extract<
  AuthFlowState,
  { step: "mfa_challenge" }
> = {
  step: "mfa_challenge",
  email: DEMO_EMAIL,
  method: "authenticator",
  challengeStatus: "active",
  attemptsRemaining: 3,
  expiresAtLabel: "Expires in 4 min",
};

export const syntheticMfaInvalidState: Extract<
  AuthFlowState,
  { step: "mfa_challenge" }
> = {
  step: "mfa_challenge",
  email: DEMO_EMAIL,
  method: "authenticator",
  challengeStatus: "invalid",
  attemptsRemaining: 2,
  expiresAtLabel: "Expires in 3 min",
};

export const syntheticMfaExpiredState: Extract<
  AuthFlowState,
  { step: "mfa_challenge" }
> = {
  step: "mfa_challenge",
  email: DEMO_EMAIL,
  method: "authenticator",
  challengeStatus: "expired",
  attemptsRemaining: 0,
  expiresAtLabel: "Expired",
};

export const syntheticAuthenticatedState: Extract<
  AuthFlowState,
  { step: "authenticated" }
> = {
  step: "authenticated",
  user: syntheticPreviewUser,
  verifiedAtLabel: "Verified Dec 23, 2026",
  mfaVerifiedLabel: "Authenticator (demo)",
};

export const syntheticTransientError: AuthErrorState = {
  kind: "transient",
  message:
    "Simulated temporary failure while reaching the verification preview. Your synthetic input was preserved.",
  canRetry: true,
};
