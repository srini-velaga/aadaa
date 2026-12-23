"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Clock,
  KeyRound,
  Loader2,
  LogOut,
  MailCheck,
  RefreshCw,
  ShieldCheck,
  ShieldOff,
} from "lucide-react";
import { DEMO_EMAIL, DEMO_MFA_CODE, DEMO_RECOVERY_CODE } from "./auth.fixtures";
import type {
  AuthErrorState,
  AuthFlowState,
  AuthPanelCallbacks,
  AuthPendingAction,
  MfaMethod,
} from "./auth.types";
import {
  maskEmailForDisplay,
  normalizeMfaInput,
  validateMfaCode,
  validateSignInIdentifier,
} from "./auth.validation";

export interface AuthPanelProps extends AuthPanelCallbacks {
  state: AuthFlowState;
  pendingAction?: AuthPendingAction;
  error?: AuthErrorState | null;
  statusMessage?: string | null;
  initialEmail?: string;
  initialCode?: string;
  initialSignOutDialogOpen?: boolean;
}

const FLOW_STEPS: Array<{
  id: AuthFlowState["step"];
  label: string;
}> = [
  { id: "signed_out", label: "Sign in" },
  { id: "verification_required", label: "Verify identity" },
  { id: "mfa_challenge", label: "MFA" },
  { id: "authenticated", label: "Preview active" },
];

const PENDING_LABELS: Record<Exclude<AuthPendingAction, null>, string> = {
  signing_in: "Continuing to verification…",
  resending_verification: "Resending synthetic verification…",
  confirming_verification: "Checking verification status…",
  verifying_mfa: "Verifying code…",
  refreshing_challenge: "Requesting new synthetic code…",
  signing_out: "Signing out…",
};

function emptySubscribe() {
  return () => {};
}

function getStepIndex(step: AuthFlowState["step"]): number {
  return FLOW_STEPS.findIndex((item) => item.id === step);
}

function getInlineStatusAnnouncement(
  pendingAction: AuthPendingAction,
  statusMessage: string | null | undefined,
  state: AuthFlowState,
): string {
  if (pendingAction) {
    return PENDING_LABELS[pendingAction];
  }
  if (statusMessage) {
    return statusMessage;
  }
  if (state.step === "signed_out" && state.reason === "user_signed_out") {
    return "You have signed out. Your preview session has ended.";
  }
  if (state.step === "signed_out" && state.reason === "session_expired") {
    return "Your preview session expired. Sign in again to continue.";
  }
  return "";
}

function StepProgress({ currentStep }: { currentStep: AuthFlowState["step"] }) {
  const activeIndex = getStepIndex(currentStep);

  return (
    <nav aria-label="Authentication flow progress" className="mb-6">
      <ol className="flex flex-wrap items-center gap-1.5 sm:gap-2">
        {FLOW_STEPS.map((item, index) => {
          const isCurrent = index === activeIndex;
          const isComplete = index < activeIndex;
          return (
            <li key={item.id} className="flex items-center">
              <span
                aria-current={isCurrent ? "step" : undefined}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium transition-colors sm:gap-1.5 sm:px-3 sm:py-1 sm:text-xs ${
                  isCurrent
                    ? "border-[#163e34] bg-[#163e34] text-[#fafaf7]"
                    : isComplete
                      ? "border-[#346957]/30 bg-[#e6eee4] text-[#163e34]"
                      : "border-[#163e34]/12 bg-[#fafaf7] text-[#496359]"
                }`}
              >
                {isComplete ? (
                  <Check size={12} aria-hidden="true" className="shrink-0" />
                ) : (
                  <span
                    className={`tabular-nums ${
                      isCurrent ? "text-[#e6eee4]" : "text-[#496359]"
                    }`}
                  >
                    {index + 1}
                  </span>
                )}
                <span>{item.label}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/**
 * Prop-driven, accessible authentication state card in the Folio design language.
 * Uses synthetic inputs and mock callbacks only; performs no network requests,
 * browser storage, cookies, or session enforcement.
 */
export function AuthPanel({
  state,
  pendingAction = null,
  error = null,
  statusMessage = null,
  initialEmail = "",
  initialCode = "",
  initialSignOutDialogOpen = false,
  onSignIn,
  onEmailChange,
  onResendVerification,
  onConfirmVerification,
  onVerifyMfa,
  onMfaCodeChange,
  onSwitchMfaMethod,
  onRequestNewChallenge,
  onRetry,
  onBackToSignIn,
  onSignOut,
  onCancelSignOut,
}: AuthPanelProps) {
  const isHydrated = useSyncExternalStore(
    emptySubscribe,
    () => true,
    () => false,
  );
  const [emailDraft, setEmailDraft] = useState(initialEmail);
  const [codeDraft, setCodeDraft] = useState(initialCode);
  const [emailFieldError, setEmailFieldError] = useState<string | null>(null);
  const [codeFieldError, setCodeFieldError] = useState<string | null>(null);
  const [signOutDialogOpen, setSignOutDialogOpen] = useState(
    initialSignOutDialogOpen,
  );
  const [prevStep, setPrevStep] = useState(state.step);

  if (prevStep !== state.step) {
    setPrevStep(state.step);
    setEmailFieldError(null);
    setCodeFieldError(null);
    if (prevStep === "mfa_challenge") {
      setCodeDraft("");
    }
    if (prevStep === "authenticated" && state.step === "signed_out") {
      setEmailDraft("");
    }
    if (state.step !== "authenticated") {
      setSignOutDialogOpen(false);
    }
  }

  const headingId = useId();
  const emailInputId = useId();
  const emailHintId = useId();
  const emailErrorId = useId();
  const codeInputId = useId();
  const codeHintId = useId();
  const codeErrorId = useId();
  const signOutTitleId = useId();
  const signOutDescId = useId();

  const headingRef = useRef<HTMLHeadingElement>(null);
  const emailInputRef = useRef<HTMLInputElement>(null);
  const codeInputRef = useRef<HTMLInputElement>(null);
  const requestNewCodeRef = useRef<HTMLButtonElement>(null);
  const errorAlertRef = useRef<HTMLDivElement>(null);
  const signOutTriggerRef = useRef<HTMLButtonElement>(null);
  const cancelSignOutRef = useRef<HTMLButtonElement>(null);

  const hasMountedRef = useRef(false);
  const prevStepRef = useRef<AuthFlowState["step"]>(state.step);
  const prevChallengeStatusRef = useRef<string | null>(
    state.step === "mfa_challenge" ? state.challengeStatus : null,
  );
  const prevErrorMessageRef = useRef<string | null>(error?.message ?? null);
  const prevDialogOpenRef = useRef(signOutDialogOpen);

  const isBusy = pendingAction !== null;
  const dialogVisible = state.step === "authenticated" && signOutDialogOpen;

  // Move keyboard focus intentionally when views, challenge states, errors, or dialogs change.
  useEffect(() => {
    if (!hasMountedRef.current) {
      hasMountedRef.current = true;
      return;
    }

    const prevStep = prevStepRef.current;
    const prevChallengeStatus = prevChallengeStatusRef.current;
    const currentChallengeStatus =
      state.step === "mfa_challenge" ? state.challengeStatus : null;

    if (prevStep !== state.step) {
      if (state.step === "mfa_challenge") {
        if (state.challengeStatus === "expired") {
          requestNewCodeRef.current?.focus();
        } else {
          codeInputRef.current?.focus();
        }
      } else {
        headingRef.current?.focus();
      }
    } else if (
      state.step === "mfa_challenge" &&
      prevChallengeStatus !== currentChallengeStatus
    ) {
      if (currentChallengeStatus === "expired") {
        requestNewCodeRef.current?.focus();
      } else {
        codeInputRef.current?.focus();
      }
    }

    prevStepRef.current = state.step;
    prevChallengeStatusRef.current = currentChallengeStatus;
  }, [state]);

  useEffect(() => {
    const currentErrorMessage = error?.message ?? null;
    if (
      currentErrorMessage &&
      currentErrorMessage !== prevErrorMessageRef.current
    ) {
      errorAlertRef.current?.focus();
    }
    prevErrorMessageRef.current = currentErrorMessage;
  }, [error]);

  useEffect(() => {
    if (dialogVisible && !prevDialogOpenRef.current) {
      cancelSignOutRef.current?.focus();
    } else if (
      !dialogVisible &&
      prevDialogOpenRef.current &&
      state.step === "authenticated"
    ) {
      signOutTriggerRef.current?.focus();
    }
    prevDialogOpenRef.current = dialogVisible;
  }, [dialogVisible, state.step]);

  function handleSignInSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) return;

    const result = validateSignInIdentifier(emailDraft);
    if (!result.ok) {
      setEmailFieldError(result.error);
      emailInputRef.current?.focus();
      return;
    }
    setEmailFieldError(null);
    setEmailDraft(result.value);
    void onSignIn?.({ email: result.value });
  }

  function handleMfaSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy || state.step !== "mfa_challenge") return;
    if (state.challengeStatus === "expired") return;

    const result = validateMfaCode(codeDraft, state.method);
    if (!result.ok) {
      setCodeFieldError(result.error);
      codeInputRef.current?.focus();
      return;
    }
    setCodeFieldError(null);
    setCodeDraft(result.value);
    void onVerifyMfa?.({ code: result.value, method: state.method });
  }

  function handleMethodSwitch(nextMethod: MfaMethod) {
    if (isBusy) return;
    setCodeFieldError(null);
    setCodeDraft("");
    onSwitchMfaMethod?.(nextMethod);
    queueMicrotask(() => {
      codeInputRef.current?.focus();
    });
  }

  function handleCancelSignOut() {
    setSignOutDialogOpen(false);
    onCancelSignOut?.();
  }

  function handlePanelKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.key === "Escape" && dialogVisible && !isBusy) {
      event.stopPropagation();
      handleCancelSignOut();
    }
  }

  const liveAnnouncement = getInlineStatusAnnouncement(
    pendingAction,
    statusMessage,
    state,
  );
  const showSuccessNotice =
    !isBusy &&
    Boolean(
      statusMessage ||
      (state.step === "signed_out" && state.reason !== undefined),
    );

  const describedByEmail = emailFieldError
    ? `${emailHintId} ${emailErrorId}`
    : emailHintId;

  const isMfaInvalid =
    state.step === "mfa_challenge" && state.challengeStatus === "invalid";
  const mfaHasError = Boolean(codeFieldError || isMfaInvalid);
  const describedByCode = mfaHasError
    ? `${codeHintId} ${codeErrorId}`
    : codeHintId;

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={isBusy ? "true" : undefined}
      onKeyDown={handlePanelKeyDown}
      className="w-full min-w-0 rounded-3xl border border-[#163e34]/12 bg-white p-6 text-[#163e34] sm:p-8"
    >
      <StepProgress currentStep={state.step} />

      {/* Persistent polite status region so screen readers receive async and post-action updates */}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className={
          isBusy || showSuccessNotice
            ? "mb-5 flex items-start gap-2.5 rounded-2xl border border-[#346957]/25 bg-[#e7eee3]/70 px-4 py-3 text-sm text-[#163e34]"
            : "sr-only"
        }
      >
        {isBusy ? (
          <>
            <Loader2
              size={17}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-[#163e34] motion-safe:animate-spin"
            />
            <span>{liveAnnouncement}</span>
          </>
        ) : showSuccessNotice ? (
          <>
            <CheckCircle2
              size={17}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-[#346957]"
            />
            <div className="min-w-0">
              {state.step === "signed_out" &&
              state.reason === "user_signed_out" ? (
                <>
                  <p className="font-medium">You have signed out</p>
                  <p className="mt-0.5 text-[#38544b]">
                    Your preview session has ended and in-memory demo state was
                    cleared.
                  </p>
                </>
              ) : state.step === "signed_out" &&
                state.reason === "session_expired" ? (
                <>
                  <p className="font-medium">Preview session expired</p>
                  <p className="mt-0.5 text-[#38544b]">
                    Start a new synthetic sign-in flow to preview verification
                    and MFA again.
                  </p>
                </>
              ) : (
                <span>{liveAnnouncement}</span>
              )}
            </div>
          </>
        ) : null}
      </div>

      {/* Recoverable error / retry banner */}
      {error ? (
        <div
          ref={errorAlertRef}
          tabIndex={-1}
          role="alert"
          className="mb-5 rounded-2xl border border-[#d6a25e]/70 bg-[#faf7f0] p-4 text-sm text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]"
        >
          <div className="flex items-start gap-3">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#d6a25e]/50 bg-[#fff1df] text-[#8a4b10]">
              <AlertCircle size={16} aria-hidden="true" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-[#163e34]">
                Action could not be completed
              </p>
              <p className="mt-1 leading-6 text-[#38544b]">{error.message}</p>
              {error.canRetry && onRetry ? (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => void onRetry()}
                  className="mt-3 inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-full border border-[#163e34] bg-white px-4 py-2 text-xs font-semibold text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <RefreshCw size={14} aria-hidden="true" />
                  Retry
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      {state.step === "signed_out" ? (
        <div>
          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg font-serif text-3xl tracking-tight text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#163e34]/45 sm:text-4xl"
          >
            Sign in to Folio
          </h2>
          <p className="mt-2 text-sm leading-6 text-[#38544b]">
            Synthetic preview only. Do not enter real credentials or personal
            email addresses.
          </p>

          <form onSubmit={handleSignInSubmit} noValidate className="mt-6">
            <fieldset disabled={isBusy} className="space-y-5">
              <legend className="sr-only">Synthetic sign-in details</legend>

              <div>
                <label
                  htmlFor={emailInputId}
                  className="block text-sm font-medium text-[#163e34]"
                >
                  Email address (synthetic)
                </label>
                <input
                  ref={emailInputRef}
                  id={emailInputId}
                  type="email"
                  inputMode="email"
                  autoComplete="off"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  placeholder={DEMO_EMAIL}
                  value={emailDraft}
                  onChange={(event) => {
                    const nextValue = event.target.value;
                    if (nextValue !== emailDraft) {
                      onEmailChange?.(nextValue);
                    }
                    setEmailDraft(nextValue);
                    if (emailFieldError) setEmailFieldError(null);
                  }}
                  aria-required="true"
                  aria-invalid={emailFieldError ? "true" : undefined}
                  aria-describedby={describedByEmail}
                  className={`mt-2 block min-h-11 w-full rounded-xl border bg-[#fafaf7] px-3.5 py-2.5 text-sm text-[#163e34] placeholder:text-[#496359]/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60 ${
                    emailFieldError ? "border-[#8a4b10]" : "border-[#163e34]/20"
                  }`}
                />
                <p
                  id={emailHintId}
                  className="mt-2 text-xs leading-5 text-[#496359]"
                >
                  Try{" "}
                  <button
                    type="button"
                    onClick={() => {
                      if (DEMO_EMAIL !== emailDraft) {
                        onEmailChange?.(DEMO_EMAIL);
                      }
                      setEmailDraft(DEMO_EMAIL);
                      setEmailFieldError(null);
                    }}
                    className="cursor-pointer font-medium text-[#163e34] underline decoration-[#163e34]/40 underline-offset-2 hover:decoration-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]"
                  >
                    {DEMO_EMAIL}
                  </button>
                  . No password is collected in this demo.
                </p>
                {emailFieldError ? (
                  <p
                    id={emailErrorId}
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-[#8a4b10]"
                  >
                    <AlertCircle
                      size={14}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0"
                    />
                    <span>{emailFieldError}</span>
                  </p>
                ) : null}
              </div>

              <div className="pt-1">
                <button
                  type="submit"
                  disabled={!isHydrated || isBusy}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2.5 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f4f43] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {pendingAction === "signing_in" ? (
                    <>
                      <Loader2
                        size={16}
                        aria-hidden="true"
                        className="motion-safe:animate-spin"
                      />
                      Continuing…
                    </>
                  ) : (
                    "Continue to verification"
                  )}
                </button>
              </div>
            </fieldset>
          </form>
        </div>
      ) : null}

      {state.step === "verification_required" ? (
        <div>
          <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-2xl border border-[#163e34]/10 bg-[#e6eee4] text-[#163e34]">
            <MailCheck size={20} aria-hidden="true" />
          </div>

          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg font-serif text-3xl tracking-tight text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#163e34]/45 sm:text-4xl"
          >
            Verify your identity
          </h2>
          <p className="mt-2 text-sm leading-6 text-[#38544b]">
            In the real app, Folio will require a verified email before opening
            any private ledger. In this preview, a link was simulated for{" "}
            <strong className="font-semibold text-[#163e34] [overflow-wrap:anywhere]">
              {maskEmailForDisplay(state.email)}
            </strong>
            .
          </p>

          <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-[#163e34]/12 bg-[#fafaf7] px-4 py-3 text-xs text-[#496359]">
            <span className="inline-flex items-center gap-1.5">
              <Clock size={14} aria-hidden="true" className="shrink-0" />
              Sent {state.sentAtLabel}
            </span>
            {state.resendCount > 0 ? (
              <span className="rounded-full bg-[#e6eee4] px-2.5 py-0.5 font-medium text-[#163e34] tabular-nums">
                Resent {state.resendCount}{" "}
                {state.resendCount === 1 ? "time" : "times"}
              </span>
            ) : null}
          </div>

          <fieldset disabled={isBusy} className="mt-6 space-y-3">
            <legend className="sr-only">Identity verification actions</legend>

            <button
              type="button"
              onClick={() => void onConfirmVerification?.()}
              className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2.5 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f4f43] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {pendingAction === "confirming_verification" ? (
                <>
                  <Loader2
                    size={16}
                    aria-hidden="true"
                    className="motion-safe:animate-spin"
                  />
                  Checking verification…
                </>
              ) : (
                "Simulate verified & continue"
              )}
            </button>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => void onResendVerification?.()}
                className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full border border-[#163e34]/20 bg-white px-4 py-2 text-sm font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
              >
                <RefreshCw size={15} aria-hidden="true" />
                Resend verification
              </button>

              <button
                type="button"
                onClick={() => {
                  setEmailFieldError(null);
                  onBackToSignIn?.();
                }}
                className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full border border-[#163e34]/20 bg-white px-4 py-2 text-sm font-medium text-[#38544b] transition-colors hover:bg-[#fafaf7] hover:text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
              >
                <ArrowLeft size={15} aria-hidden="true" />
                Use a different email
              </button>
            </div>
          </fieldset>
        </div>
      ) : null}

      {state.step === "mfa_challenge" ? (
        <div>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl border border-[#163e34]/10 bg-[#e6eee4] text-[#163e34]">
              <KeyRound size={20} aria-hidden="true" />
            </div>

            {state.expiresAtLabel ? (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                  state.challengeStatus === "expired"
                    ? "border-[#d6a25e]/70 bg-[#fff1df] text-[#163e34]"
                    : "border-[#163e34]/12 bg-[#fafaf7] text-[#38544b]"
                }`}
              >
                <Clock size={13} aria-hidden="true" className="shrink-0" />
                {state.expiresAtLabel}
              </span>
            ) : null}
          </div>

          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg font-serif text-3xl tracking-tight text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#163e34]/45 sm:text-4xl"
          >
            Multi-factor verification
          </h2>
          <p className="mt-2 text-sm leading-6 text-[#38544b] [overflow-wrap:anywhere]">
            {state.method === "authenticator"
              ? `Enter the 6-digit synthetic code for ${maskEmailForDisplay(state.email)}.`
              : `Enter a synthetic recovery code for ${maskEmailForDisplay(state.email)}.`}
          </p>

          {state.challengeStatus === "expired" ? (
            <div
              role="alert"
              className="mt-5 rounded-2xl border border-[#d6a25e]/70 bg-[#faf7f0] p-4 text-sm text-[#163e34]"
            >
              <div className="flex items-start gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#d6a25e]/50 bg-[#fff1df] text-[#8a4b10]">
                  <Clock size={16} aria-hidden="true" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">This challenge expired</p>
                  <p className="mt-1 leading-6 text-[#38544b]">
                    For security, expired MFA codes cannot be submitted. Request
                    a fresh synthetic challenge to continue.
                  </p>
                </div>
              </div>
            </div>
          ) : null}

          <form onSubmit={handleMfaSubmit} noValidate className="mt-6">
            <fieldset disabled={isBusy} className="space-y-5">
              <legend className="sr-only">Multi-factor code entry</legend>

              <div>
                <label
                  htmlFor={codeInputId}
                  className="block text-sm font-medium text-[#163e34]"
                >
                  {state.method === "authenticator"
                    ? "6-digit authenticator code (synthetic)"
                    : "Recovery code (synthetic)"}
                </label>

                <input
                  ref={codeInputRef}
                  id={codeInputId}
                  type="text"
                  inputMode={
                    state.method === "authenticator" ? "numeric" : "text"
                  }
                  pattern={
                    state.method === "authenticator" ? "[0-9]*" : undefined
                  }
                  maxLength={state.method === "recovery_code" ? 24 : undefined}
                  autoComplete="off"
                  autoCapitalize={
                    state.method === "recovery_code" ? "characters" : "none"
                  }
                  autoCorrect="off"
                  spellCheck={false}
                  disabled={state.challengeStatus === "expired"}
                  placeholder={
                    state.method === "authenticator"
                      ? DEMO_MFA_CODE
                      : DEMO_RECOVERY_CODE
                  }
                  value={codeDraft}
                  onChange={(event) => {
                    const nextValue =
                      state.method === "authenticator"
                        ? normalizeMfaInput(event.target.value, "authenticator")
                        : event.target.value;
                    if (nextValue !== codeDraft) {
                      onMfaCodeChange?.(nextValue);
                    }
                    setCodeDraft(nextValue);
                    if (codeFieldError) setCodeFieldError(null);
                  }}
                  aria-required="true"
                  aria-invalid={mfaHasError ? "true" : undefined}
                  aria-describedby={describedByCode}
                  className={`mt-2 block min-h-12 w-full rounded-xl border bg-[#fafaf7] px-4 py-2.5 text-center font-mono text-lg tracking-[0.22em] text-[#163e34] placeholder:tracking-normal placeholder:text-[#496359]/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60 ${
                    mfaHasError ? "border-[#8a4b10]" : "border-[#163e34]/20"
                  }`}
                />

                <p
                  id={codeHintId}
                  className="mt-2 text-xs leading-5 text-[#496359]"
                >
                  Synthetic demo code:{" "}
                  <button
                    type="button"
                    disabled={state.challengeStatus === "expired"}
                    onClick={() => {
                      const sample =
                        state.method === "authenticator"
                          ? DEMO_MFA_CODE
                          : DEMO_RECOVERY_CODE;
                      if (sample !== codeDraft) {
                        onMfaCodeChange?.(sample);
                      }
                      setCodeDraft(sample);
                      setCodeFieldError(null);
                      codeInputRef.current?.focus();
                    }}
                    className="cursor-pointer font-mono font-semibold text-[#163e34] underline decoration-[#163e34]/40 underline-offset-2 hover:decoration-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {state.method === "authenticator"
                      ? DEMO_MFA_CODE
                      : DEMO_RECOVERY_CODE}
                  </button>
                </p>

                {codeFieldError ? (
                  <p
                    id={codeErrorId}
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-[#8a4b10]"
                  >
                    <AlertCircle
                      size={14}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0"
                    />
                    <span>{codeFieldError}</span>
                  </p>
                ) : isMfaInvalid ? (
                  <p
                    id={codeErrorId}
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-[#8a4b10]"
                  >
                    <AlertCircle
                      size={14}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0"
                    />
                    <span>
                      That code did not match.{" "}
                      {typeof state.attemptsRemaining === "number"
                        ? `${state.attemptsRemaining} ${
                            state.attemptsRemaining === 1
                              ? "attempt"
                              : "attempts"
                          } remaining before challenge reset.`
                        : "Check the synthetic demo code and try again."}
                    </span>
                  </p>
                ) : null}
              </div>

              {state.challengeStatus === "expired" ? (
                <button
                  ref={requestNewCodeRef}
                  type="button"
                  onClick={() => {
                    setCodeFieldError(null);
                    setCodeDraft("");
                    void onRequestNewChallenge?.();
                  }}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2.5 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f4f43] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <RefreshCw size={16} aria-hidden="true" />
                  Request new code
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!isHydrated || isBusy}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2.5 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f4f43] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {pendingAction === "verifying_mfa" ? (
                    <>
                      <Loader2
                        size={16}
                        aria-hidden="true"
                        className="motion-safe:animate-spin"
                      />
                      Verifying…
                    </>
                  ) : (
                    "Verify code"
                  )}
                </button>
              )}

              <div className="flex flex-col gap-2.5 border-t border-[#163e34]/10 pt-4 sm:flex-row sm:items-center sm:justify-between">
                <button
                  type="button"
                  onClick={() =>
                    handleMethodSwitch(
                      state.method === "authenticator"
                        ? "recovery_code"
                        : "authenticator",
                    )
                  }
                  className="cursor-pointer text-left text-xs font-medium text-[#163e34] underline decoration-[#163e34]/40 underline-offset-2 hover:decoration-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {state.method === "authenticator"
                    ? "Use a recovery code instead"
                    : "Use authenticator code instead"}
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setCodeFieldError(null);
                    setCodeDraft("");
                    onBackToSignIn?.();
                  }}
                  className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-[#496359] hover:text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <ArrowLeft size={13} aria-hidden="true" />
                  Back to sign in
                </button>
              </div>
            </fieldset>
          </form>
        </div>
      ) : null}

      {state.step === "authenticated" ? (
        <div>
          <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-2xl border border-[#346957]/20 bg-[#e6eee4] text-[#163e34]">
            <ShieldCheck size={20} aria-hidden="true" />
          </div>

          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg font-serif text-3xl tracking-tight text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#163e34]/45 sm:text-4xl"
          >
            Preview session active
          </h2>
          <p className="mt-2 text-sm leading-6 text-[#38544b]">
            All authentication UI steps completed in memory. No real session
            cookie, token, or database access is active.
          </p>

          <dl className="mt-6 space-y-3 rounded-2xl border border-[#163e34]/12 bg-[#fafaf7] p-4 text-sm">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <dt className="text-[#496359]">Synthetic owner</dt>
              <dd className="font-semibold text-[#163e34]">
                {state.user.displayName}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-[#163e34]/10 pt-3">
              <dt className="text-[#496359]">Email</dt>
              <dd className="min-w-0 font-mono text-xs text-[#163e34] [overflow-wrap:anywhere] sm:text-sm">
                {maskEmailForDisplay(state.user.email)}
              </dd>
            </div>
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-[#163e34]/10 pt-3">
              <dt className="text-[#496359]">Workspace</dt>
              <dd className="text-[#163e34]">{state.user.workspaceLabel}</dd>
            </div>
            <div className="flex flex-wrap gap-2 border-t border-[#163e34]/10 pt-3">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#346957]/25 bg-[#e6eee4] px-3 py-1 text-xs font-medium text-[#163e34]">
                <MailCheck size={13} aria-hidden="true" />
                Identity verified
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#346957]/25 bg-[#e6eee4] px-3 py-1 text-xs font-medium text-[#163e34]">
                <ShieldCheck size={13} aria-hidden="true" />
                MFA verified
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#163e34]/12 bg-white px-3 py-1 text-xs font-medium text-[#496359]">
                <ShieldOff size={13} aria-hidden="true" />
                No real session cookie
              </span>
            </div>
          </dl>

          {!dialogVisible ? (
            <div className="mt-6">
              <button
                ref={signOutTriggerRef}
                type="button"
                disabled={isBusy}
                onClick={() => setSignOutDialogOpen(true)}
                className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full border border-[#163e34]/25 bg-white px-5 py-2.5 text-sm font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
              >
                <LogOut size={16} aria-hidden="true" />
                Sign out
              </button>
            </div>
          ) : (
            <div
              role="alertdialog"
              aria-labelledby={signOutTitleId}
              aria-describedby={signOutDescId}
              className="mt-6 rounded-2xl border border-[#d6a25e]/70 bg-[#faf7f0] p-5"
            >
              <h3
                id={signOutTitleId}
                className="font-serif text-2xl tracking-tight text-[#163e34]"
              >
                Sign out of Folio?
              </h3>
              <p
                id={signOutDescId}
                className="mt-2 text-sm leading-6 text-[#38544b]"
              >
                This ends this preview session and clears all in-memory demo
                inputs. In the live app, signing out will revoke your session
                token.
              </p>

              <fieldset
                disabled={isBusy}
                className="mt-5 flex flex-col gap-2.5 sm:flex-row sm:justify-end"
              >
                <legend className="sr-only">Sign-out confirmation</legend>
                <button
                  ref={cancelSignOutRef}
                  type="button"
                  onClick={handleCancelSignOut}
                  className="inline-flex min-h-11 cursor-pointer items-center justify-center rounded-full border border-[#163e34]/25 bg-white px-5 py-2 text-sm font-medium text-[#163e34] transition-colors hover:bg-[#fafaf7] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setCodeDraft("");
                    setEmailFieldError(null);
                    setCodeFieldError(null);
                    void onSignOut?.();
                  }}
                  className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f4f43] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {pendingAction === "signing_out" ? (
                    <>
                      <Loader2
                        size={15}
                        aria-hidden="true"
                        className="motion-safe:animate-spin"
                      />
                      Signing out…
                    </>
                  ) : (
                    <>
                      <LogOut size={15} aria-hidden="true" />
                      Confirm sign out
                    </>
                  )}
                </button>
              </fieldset>
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}
