"use client";

import Link from "next/link";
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
  Fingerprint,
  KeyRound,
  Loader2,
  LogOut,
  MailCheck,
  RefreshCw,
  ShieldCheck,
  ShieldOff,
  Smartphone,
} from "lucide-react";
import { LIVE_COPY, PREVIEW_COPY } from "./auth.copy";
import { AuthenticatorSetupForm } from "./authenticator-setup";
import { CodeForm } from "./code-form";
import { DEMO_EMAIL, DEMO_MFA_CODE, DEMO_RECOVERY_CODE } from "./auth.fixtures";
import { ICON_CLASS, TILE_CLASS } from "../transactions/transactions.styles";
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
  validateEmailCode,
  validateMfaCode,
  validateSignInIdentifier,
} from "./auth.validation";

export interface AuthPanelProps extends AuthPanelCallbacks {
  /** Real sign-in. Without it the panel is the synthetic preview. */
  live?: boolean;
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
  label?: string;
}> = [
  { id: "signed_out", label: "Sign in" },
  { id: "verification_required", label: "Verify identity" },
  { id: "mfa_challenge", label: "MFA" },
  { id: "authenticated" },
];

function emptySubscribe() {
  return () => {};
}

function getStepIndex(step: AuthFlowState["step"]): number {
  // A first sign-in sets up MFA in place of the challenge.
  const shown = step === "authenticator_setup" ? "mfa_challenge" : step;
  return FLOW_STEPS.findIndex((item) => item.id === shown);
}

function getInlineStatusAnnouncement(
  pendingAction: AuthPendingAction,
  statusMessage: string | null | undefined,
  state: AuthFlowState,
  copy: typeof LIVE_COPY,
): string {
  // Also while something runs, because that can wait for the person.
  if (statusMessage) {
    return statusMessage;
  }
  if (pendingAction) {
    return copy.pending[pendingAction];
  }
  if (state.step === "signed_out" && state.reason === "user_signed_out") {
    return copy.signedOut.announcement;
  }
  if (state.step === "signed_out" && state.reason === "session_expired") {
    return copy.expired.announcement;
  }
  if (state.step === "signed_out" && state.reason === "inactive") {
    return copy.inactive.announcement;
  }
  if (state.step === "signed_out" && state.reason === "no_access") {
    return copy.noAccess.announcement;
  }
  return "";
}

function StepProgress({
  currentStep,
  lastStep,
}: {
  currentStep: AuthFlowState["step"];
  lastStep: string;
}) {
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
                    ? "border-ink bg-action text-ivory"
                    : isComplete
                      ? "border-action bg-mint text-ink"
                      : "border-transparent bg-page text-muted"
                }`}
              >
                {isComplete ? (
                  <Check size={12} aria-hidden="true" className="shrink-0" />
                ) : (
                  <span
                    className={`tabular-nums ${
                      isCurrent ? "text-ivory" : "text-muted"
                    }`}
                  >
                    {index + 1}
                  </span>
                )}
                <span>{item.label ?? lastStep}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/**
 * Prop-driven, accessible authentication state card in the aadaa design language.
 * Performs no network requests, browser storage, cookies, or session enforcement
 * itself. The preview passes mock callbacks, and live sign-in passes real ones.
 */
export function AuthPanel({
  live = false,
  state,
  pendingAction = null,
  error = null,
  statusMessage = null,
  initialEmail = "",
  initialCode = "",
  initialSignOutDialogOpen = false,
  onSignIn,
  onUsePasskey,
  onEmailChange,
  onResendVerification,
  onConfirmVerification,
  onVerifyEmailCode,
  onStartSetup,
  onConfirmSetup,
  onVerifyMfa,
  onMfaCodeChange,
  onSwitchMfaMethod,
  onRequestNewChallenge,
  onRetry,
  onBackToSignIn,
  onSignOut,
  onCancelSignOut,
}: AuthPanelProps) {
  const copy = live ? LIVE_COPY : PREVIEW_COPY;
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
    copy,
  );
  const ended = {
    session_expired: copy.expired,
    inactive: copy.inactive,
    no_access: copy.noAccess,
    user_signed_out: copy.signedOut,
  }[(state.step === "signed_out" && state.reason) || "user_signed_out"];
  const showSuccessNotice =
    !isBusy &&
    Boolean(
      statusMessage ||
      (state.step === "signed_out" && state.reason !== undefined),
    );

  // Live sign-in has no hints, because they only offer sample values.
  const describe = (hintId: string, errorId: string, hasError: boolean) =>
    [!live && hintId, hasError && errorId].filter(Boolean).join(" ") ||
    undefined;
  const describedByEmail = describe(
    emailHintId,
    emailErrorId,
    Boolean(emailFieldError),
  );

  const sampleCode =
    state.step === "mfa_challenge" && state.method === "recovery_code"
      ? DEMO_RECOVERY_CODE
      : DEMO_MFA_CODE;
  const isMfaInvalid =
    state.step === "mfa_challenge" && state.challengeStatus === "invalid";
  const mfaHasError = Boolean(codeFieldError || isMfaInvalid);
  const describedByCode = describe(codeHintId, codeErrorId, mfaHasError);

  return (
    <section
      aria-labelledby={headingId}
      // Not while something asks the person, because a screen reader may skip a busy part.
      aria-busy={isBusy && !statusMessage ? "true" : undefined}
      onKeyDown={handlePanelKeyDown}
      className={`${TILE_CLASS} w-full min-w-0 text-ink`}
    >
      <StepProgress currentStep={state.step} lastStep={copy.lastStep} />

      {/* Persistent polite status region so screen readers receive async and post-action updates */}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className={
          isBusy || showSuccessNotice
            ? "mb-5 flex items-start gap-2.5 rounded-2xl border border-action bg-soft px-4 py-3 text-sm text-ink"
            : "sr-only"
        }
      >
        {isBusy ? (
          <>
            <Loader2
              size={17}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-ink motion-safe:animate-spin"
            />
            <span>{liveAnnouncement}</span>
          </>
        ) : showSuccessNotice ? (
          <>
            <CheckCircle2
              size={17}
              aria-hidden="true"
              className="mt-0.5 shrink-0 text-action"
            />
            <div className="min-w-0">
              {!statusMessage && state.step === "signed_out" && state.reason ? (
                <>
                  <p className="font-medium">{ended.title}</p>
                  <p className="mt-0.5 text-muted">{ended.detail}</p>
                </>
              ) : (
                <span>{liveAnnouncement}</span>
              )}
            </div>
          </>
        ) : null}
      </div>

      {live ? <div data-robot-check /> : null}

      {/* Recoverable error / retry banner */}
      {error ? (
        <div
          ref={errorAlertRef}
          tabIndex={-1}
          role="alert"
          className="mb-5 rounded-2xl border border-warning bg-caution p-4 text-sm text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          <div className="flex flex-wrap items-start gap-3">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-warning bg-caution text-warning">
              <AlertCircle size={16} aria-hidden="true" />
            </div>
            <div className="min-w-0 flex-1 basis-40">
              <p className="font-semibold text-ink">
                Action could not be completed
              </p>
              <p className="mt-1 leading-6 text-muted">{error.message}</p>
              {error.canRetry && onRetry ? (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => void onRetry()}
                  className="mt-3 inline-flex whitespace-nowrap min-h-11 cursor-pointer items-center gap-2 rounded-full border border-ink bg-white px-4 py-2 text-xs font-semibold text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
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
            className="w-fit rounded-lg text-3xl font-extrabold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action sm:text-4xl"
          >
            Sign in to aadaa
          </h2>
          {onUsePasskey ? (
            <div className="mt-6 border-b border-ink/10 pb-6">
              <button
                type="button"
                disabled={isBusy}
                onClick={() => void onUsePasskey()}
                className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
              >
                <Fingerprint size={16} aria-hidden="true" />
                Sign in with a passkey
              </button>
              <p className="mt-3 text-sm leading-6 text-muted">
                Your face, your fingerprint or your device’s PIN, and no codes.
                You can set it up after signing in with your email once.
              </p>
            </div>
          ) : null}
          <p
            className={`${onUsePasskey ? "mt-6" : "mt-2"} text-sm leading-6 text-muted`}
          >
            {copy.signIn.intro}
          </p>

          <form onSubmit={handleSignInSubmit} noValidate className="mt-6">
            <fieldset disabled={isBusy} className="space-y-5">
              <legend className="sr-only">{copy.signIn.legend}</legend>

              <div>
                <label
                  htmlFor={emailInputId}
                  className="block text-sm font-medium text-ink"
                >
                  {copy.signIn.label}
                </label>
                <input
                  ref={emailInputRef}
                  id={emailInputId}
                  type="email"
                  inputMode="email"
                  autoComplete={live ? "email" : "off"}
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck={false}
                  placeholder={live ? undefined : DEMO_EMAIL}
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
                  className={`mt-2 block min-h-11 w-full rounded-xl border bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 ${
                    emailFieldError ? "border-warning" : "border-muted"
                  }`}
                />
                {live ? null : (
                  <p
                    id={emailHintId}
                    className="mt-2 text-xs leading-5 text-muted"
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
                      className="cursor-pointer font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                    >
                      {DEMO_EMAIL}
                    </button>
                    . No password is collected in this demo.
                  </p>
                )}
                {emailFieldError ? (
                  <p
                    id={emailErrorId}
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-warning"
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

              {live ? (
                <p className="text-sm leading-6 text-muted">
                  Before your first sign-in, read what we store and why in our{" "}
                  <Link
                    href="/privacy"
                    prefetch={false}
                    className="font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                  >
                    privacy policy
                  </Link>
                  .
                </p>
              ) : null}

              <div className="pt-1">
                <button
                  type="submit"
                  disabled={!isHydrated || isBusy}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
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
                    copy.signIn.submit
                  )}
                </button>
              </div>
            </fieldset>
          </form>
        </div>
      ) : null}

      {state.step === "verification_required" ? (
        <div>
          <div className={`${ICON_CLASS} mb-4`}>
            <MailCheck size={20} aria-hidden="true" />
          </div>

          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg text-3xl font-extrabold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action sm:text-4xl"
          >
            {copy.verify.title}
          </h2>
          <p className="mt-2 text-sm leading-6 text-muted">
            {live
              ? "If this address has an account, we sent a code to"
              : "In the real app, aadaa will require a verified email before opening any private ledger. In this preview, a link was simulated for"}{" "}
            <strong className="font-semibold text-ink [overflow-wrap:anywhere]">
              {maskEmailForDisplay(state.email)}
            </strong>
            .{live ? " If none comes, try again in a few minutes." : null}
          </p>

          <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl bg-page px-4 py-3 text-xs text-muted">
            <span className="inline-flex items-center gap-1.5">
              <Clock size={14} aria-hidden="true" className="shrink-0" />
              {live ? "Requested" : "Sent"} {state.sentAtLabel}
            </span>
            {state.resendCount > 0 ? (
              <span className="rounded-full bg-mint px-2.5 py-0.5 font-medium text-ink tabular-nums">
                {live ? "Requested again" : "Resent"} {state.resendCount}{" "}
                {state.resendCount === 1 ? "time" : "times"}
              </span>
            ) : null}
          </div>

          {live ? (
            <CodeForm
              label="Code from the email"
              legend="Emailed code"
              submit="Continue"
              validate={validateEmailCode}
              disabled={!isHydrated || isBusy}
              onSubmit={(code) => void onVerifyEmailCode?.(code)}
            />
          ) : null}

          <fieldset
            disabled={isBusy}
            className={`${live ? "mt-3" : "mt-6"} space-y-3`}
          >
            <legend className="sr-only">Identity verification actions</legend>

            {live ? null : (
              <button
                type="button"
                onClick={() => void onConfirmVerification?.()}
                className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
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
            )}

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => void onResendVerification?.()}
                className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full border border-muted bg-white px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
              >
                <RefreshCw size={15} aria-hidden="true" />
                {copy.verify.resend}
              </button>

              <button
                type="button"
                onClick={() => {
                  setEmailFieldError(null);
                  onBackToSignIn?.();
                }}
                className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full border border-muted bg-white px-4 py-2 text-sm font-medium text-muted transition-colors hover:bg-soft hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
              >
                <ArrowLeft size={15} aria-hidden="true" />
                Use a different email
              </button>
            </div>
          </fieldset>
        </div>
      ) : null}

      {state.step === "authenticator_setup" ? (
        <div>
          <div className={`${ICON_CLASS} mb-4`}>
            <Smartphone size={20} aria-hidden="true" />
          </div>
          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg text-3xl font-extrabold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action sm:text-4xl"
          >
            Set up your authenticator app
          </h2>
          <p className="mt-2 text-sm leading-6 text-muted">
            Each time you sign in, aadaa asks for a code from an app that only
            you have. Any authenticator app works, such as Google Authenticator,
            1Password or Apple Passwords.
          </p>
          {state.setup ? (
            <AuthenticatorSetupForm
              key={state.setup.id}
              setup={state.setup}
              disabled={isBusy}
              refusal={
                state.codeStatus === "invalid"
                  ? `That code did not match. ${copy.mfa.invalid}`
                  : null
              }
              onSubmit={(code) => void onConfirmSetup?.(code)}
            />
          ) : (
            <button
              type="button"
              disabled={!isHydrated || isBusy}
              onClick={() => void onStartSetup?.()}
              className="mt-6 inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
            >
              Show my QR code
            </button>
          )}
          <button
            type="button"
            disabled={isBusy}
            onClick={() => onBackToSignIn?.()}
            className="mt-3 inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full border border-muted bg-white px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:border-dashed disabled:text-ink/65"
          >
            <ArrowLeft size={15} aria-hidden="true" />
            Back to sign in
          </button>
        </div>
      ) : null}

      {state.step === "mfa_challenge" ? (
        <div>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className={ICON_CLASS}>
              <KeyRound size={20} aria-hidden="true" />
            </div>

            {state.expiresAtLabel ? (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                  state.challengeStatus === "expired"
                    ? "border-warning bg-caution text-ink"
                    : "border-transparent bg-page text-muted"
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
            className="w-fit rounded-lg text-3xl font-extrabold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action sm:text-4xl"
          >
            Multi-factor verification
          </h2>
          <p className="mt-2 text-sm leading-6 text-muted [overflow-wrap:anywhere]">
            {state.method === "authenticator"
              ? copy.mfa.intro(maskEmailForDisplay(state.email))
              : `Enter a synthetic recovery code for ${maskEmailForDisplay(state.email)}.`}
          </p>

          {state.challengeStatus === "expired" ? (
            <div
              role="alert"
              className="mt-5 rounded-2xl border border-warning bg-caution p-4 text-sm text-ink"
            >
              <div className="flex items-start gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-warning bg-caution text-warning">
                  <Clock size={16} aria-hidden="true" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">This challenge expired</p>
                  <p className="mt-1 leading-6 text-muted">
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
                  className="block text-sm font-medium text-ink"
                >
                  {state.method === "authenticator"
                    ? copy.mfa.label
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
                  autoComplete={live ? "one-time-code" : "off"}
                  autoCapitalize={
                    state.method === "recovery_code" ? "characters" : "none"
                  }
                  autoCorrect="off"
                  spellCheck={false}
                  disabled={state.challengeStatus === "expired"}
                  placeholder={live ? undefined : sampleCode}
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
                  className={`mt-2 block min-h-12 w-full rounded-xl border bg-white px-4 py-2.5 text-center font-mono text-lg tracking-[0.22em] text-ink placeholder:tracking-normal placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 ${
                    mfaHasError ? "border-warning" : "border-muted"
                  }`}
                />

                {live ? null : (
                  <p
                    id={codeHintId}
                    className="mt-2 text-xs leading-5 text-muted"
                  >
                    Synthetic demo code:{" "}
                    <button
                      type="button"
                      disabled={state.challengeStatus === "expired"}
                      onClick={() => {
                        if (sampleCode !== codeDraft) {
                          onMfaCodeChange?.(sampleCode);
                        }
                        setCodeDraft(sampleCode);
                        setCodeFieldError(null);
                        codeInputRef.current?.focus();
                      }}
                      className="cursor-pointer font-mono font-semibold text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65"
                    >
                      {sampleCode}
                    </button>
                  </p>
                )}
                {codeFieldError ? (
                  <p
                    id={codeErrorId}
                    role="alert"
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-warning"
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
                    className="mt-2 flex items-start gap-1.5 text-xs font-medium text-warning"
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
                        : copy.mfa.invalid}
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
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
                >
                  <RefreshCw size={16} aria-hidden="true" />
                  Request new code
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!isHydrated || isBusy}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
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

              <div className="flex flex-col gap-2.5 border-t border-ink/10 pt-4 sm:flex-row sm:items-center sm:justify-between">
                {live ? null : (
                  <button
                    type="button"
                    onClick={() =>
                      handleMethodSwitch(
                        state.method === "authenticator"
                          ? "recovery_code"
                          : "authenticator",
                      )
                    }
                    className="cursor-pointer text-left text-xs font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65"
                  >
                    {state.method === "authenticator"
                      ? "Use a recovery code instead"
                      : "Use authenticator code instead"}
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => {
                    setCodeFieldError(null);
                    setCodeDraft("");
                    onBackToSignIn?.();
                  }}
                  className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 text-sm font-medium text-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65"
                >
                  <ArrowLeft size={13} aria-hidden="true" />
                  Back to sign in
                </button>
              </div>
            </fieldset>
          </form>

          {live ? (
            <details className="mt-4 border-t border-ink/10 pt-2 text-sm text-muted">
              <summary className="flex min-h-11 w-fit cursor-pointer items-center rounded-lg font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
                Lost your authenticator?
              </summary>
              <p className="leading-6">
                If you added a backup, enter a code from it here. Then remove
                the lost one after you sign in. If you have no backup, contact
                the person who invited you. They will check it is you and reset
                it. An email can’t do this.
              </p>
            </details>
          ) : null}
        </div>
      ) : null}

      {state.step === "authenticated" ? (
        <div>
          <div className={`${ICON_CLASS} mb-4`}>
            <ShieldCheck size={20} aria-hidden="true" />
          </div>

          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-lg text-3xl font-extrabold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action sm:text-4xl"
          >
            {copy.signedIn.title}
          </h2>
          <p className="mt-2 text-sm leading-6 text-muted">
            {copy.signedIn.intro}
          </p>

          <dl className="mt-6 space-y-3 rounded-2xl bg-page p-4 text-sm">
            {state.user.displayName ? (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-muted">Synthetic owner</dt>
                <dd className="font-semibold text-ink">
                  {state.user.displayName}
                </dd>
              </div>
            ) : null}
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-ink/10 not-first:border-t not-first:pt-3">
              <dt className="text-muted">Email</dt>
              <dd className="min-w-0 font-mono text-xs text-ink [overflow-wrap:anywhere] sm:text-sm">
                {maskEmailForDisplay(state.user.email)}
              </dd>
            </div>
            {state.user.workspaceLabel ? (
              <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-ink/10 pt-3">
                <dt className="text-muted">Workspace</dt>
                <dd className="text-ink">{state.user.workspaceLabel}</dd>
              </div>
            ) : null}
            <div className="flex flex-wrap gap-2 border-t border-ink/10 pt-3">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-action bg-mint px-3 py-1 text-xs font-medium text-ink">
                <MailCheck size={13} aria-hidden="true" />
                Identity verified
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-action bg-mint px-3 py-1 text-xs font-medium text-ink">
                <ShieldCheck size={13} aria-hidden="true" />
                MFA verified
              </span>
              {live ? null : (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-ink/12 bg-white px-3 py-1 text-xs font-medium text-muted">
                  <ShieldOff size={13} aria-hidden="true" />
                  No real session cookie
                </span>
              )}
            </div>
          </dl>

          {!dialogVisible ? (
            <div className="mt-6">
              <button
                ref={signOutTriggerRef}
                type="button"
                disabled={isBusy}
                onClick={() => setSignOutDialogOpen(true)}
                className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full border border-muted bg-white px-5 py-2.5 text-sm font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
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
              className="mt-6 rounded-2xl border border-warning bg-caution p-5"
            >
              <h3
                id={signOutTitleId}
                className="font-semibold text-2xl tracking-tight text-ink"
              >
                Sign out of aadaa?
              </h3>
              <p
                id={signOutDescId}
                className="mt-2 text-sm leading-6 text-muted"
              >
                {copy.signOut}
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
                  className="inline-flex min-h-11 cursor-pointer items-center justify-center rounded-full border border-muted bg-white px-5 py-2 text-sm font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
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
                  className="inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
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
