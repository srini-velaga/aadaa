"use client";

import Link from "next/link";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";
import {
  AlertCircle,
  Check,
  ChevronLeft,
  KeyRound,
  Loader2,
  Mail,
} from "lucide-react";
import { TILE_CLASS } from "../transactions/transactions.styles";
import type {
  AuthErrorState,
  AuthFlowState,
  AuthPanelCallbacks,
  AuthPendingAction,
  SignedOutReason,
} from "./auth.types";
import {
  maskEmailForDisplay,
  validateAuthenticatorCode,
  validateEmailCode,
  validateSignInIdentifier,
} from "./auth.validation";
import { AuthenticatorSetupForm } from "./authenticator-setup";
import { CodeForm, SubmitButton } from "./code-form";

const FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";
const BUTTON = `inline-flex min-h-12 w-full cursor-pointer items-center justify-center gap-2 rounded-full px-5 py-2.5 text-center text-sm font-semibold transition-colors ${FOCUS} disabled:cursor-not-allowed`;
const MAIN_BUTTON = `${BUTTON} bg-action text-ivory hover:bg-ink disabled:bg-muted`;
const OTHER_BUTTON = `${BUTTON} bg-page text-ink hover:bg-soft disabled:text-ink/65`;
const LINK = `inline-flex min-h-11 cursor-pointer items-center justify-center gap-1 rounded-lg text-center text-sm font-semibold text-action hover:text-ink hover:underline ${FOCUS} disabled:cursor-not-allowed disabled:text-ink/65 disabled:no-underline`;

const PENDING: Record<Exclude<AuthPendingAction, null>, string> = {
  signing_in: "Sending a code…",
  using_passkey: "Waiting for your passkey…",
  resending_verification: "Sending another code…",
  confirming_verification: "Checking the code…",
  starting_setup: "Making your QR code…",
  verifying_mfa: "Checking the code…",
  signing_out: "Signing out…",
};

const ENDED: Record<
  Exclude<SignedOutReason, "user_signed_out">,
  [title: string, detail: string]
> = {
  signed_out_elsewhere: [
    "You signed out in another tab",
    "This browser no longer shows your private data.",
  ],
  session_expired: ["Your session ended", "Sign in again to continue."],
  inactive: [
    "You were signed out",
    "aadaa was not used for 30 minutes. Sign in again to continue.",
  ],
  no_access: ["You don't have access yet", "Ask the person who invited you."],
};

export interface AuthPanelProps extends AuthPanelCallbacks {
  state: AuthFlowState;
  pendingAction?: AuthPendingAction;
  error?: AuthErrorState | null;
  statusMessage?: string | null;
}

/** Whether no other button of the page does what failed. */
const needsRetry = (error: AuthErrorState | null) =>
  error !== null &&
  error.canRetry &&
  (!error.during || error.during === "signing_out");

/** A double click that began on the screen before, where another button stood here. */
const secondOfTwo = (event: React.MouseEvent) => event.detail > 1;

/** What someone who is signed out picked. Nothing yet means the first screen. */
type View = "email" | "first" | null;

function screenOf(
  state: AuthFlowState,
  view: View,
  passkeys: boolean,
  pendingAction: AuthPendingAction,
) {
  switch (state.step) {
    case "signed_out":
      if (pendingAction === "using_passkey") return "passkey";
      return view ?? (passkeys ? "choose" : "email");
    case "verification_required":
      return state.codeStatus === "expired" ? "expired" : "email_code";
    case "authenticator_setup":
      return state.setup ? "scan" : "setup";
    case "mfa_challenge":
      return "authenticator";
    case "authenticated":
      return "ready";
  }
}

function PrivacyLink() {
  return (
    <Link href="/privacy" prefetch={false} className={LINK}>
      Privacy policy
    </Link>
  );
}

/**
 * The steps from an email address or a passkey to a session, one task and one heading
 * at a time. It asks no server and stores nothing. The session behind it does.
 */
export function AuthPanel({
  state,
  pendingAction = null,
  error: latestError = null,
  statusMessage = null,
  onSignIn,
  onUsePasskey,
  onCancelPasskey,
  onResendCode,
  onVerifyEmailCode,
  onStartSetup,
  onConfirmSetup,
  onVerifyMfa,
  onRetry,
  onBack,
  onSignOut,
}: AuthPanelProps) {
  const [view, setView] = useState<View>(null);
  const [email, setEmail] = useState("");
  const [emailProblem, setEmailProblem] = useState<string | null>(null);
  const [canceled, setCanceled] = useState(0);
  const [moved, setMoved] = useState(false);
  const [readError, setReadError] = useState<AuthErrorState | null>(null);
  const [lastStep, setLastStep] = useState(state.step);
  if (lastStep !== state.step) {
    setLastStep(state.step);
    setEmailProblem(null);
    setMoved(false);
    // It ended without them asking to change the address, so they start over.
    if (state.step === "signed_out" && state.reason) setView(null);
    // The reason comes later, once a sign-out is confirmed.
    if (lastStep === "authenticated") {
      setView(null);
      setEmail("");
    }
  }

  const headingId = useId();
  const introId = useId();
  const noticeId = useId();
  const emailId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const errorRef = useRef<HTMLDivElement>(null);

  const busy = pendingAction !== null;
  const error = latestError === readError ? null : latestError;
  const screen = screenOf(state, view, Boolean(onUsePasskey), pendingAction);
  const reason =
    state.step === "signed_out" && !moved && !error ? state.reason : undefined;
  const justSignedOut = reason === "user_signed_out" && !statusMessage;

  const shown = useRef(screen);
  useEffect(() => {
    if (shown.current === screen) return;
    shown.current = screen;
    // A form for a code takes the focus itself.
    if (screen === "email" || screen === "first") emailRef.current?.focus();
    else if (screen !== "email_code" && screen !== "authenticator")
      headingRef.current?.focus();
  }, [screen]);

  // The heading was not there to take the focus while the session ended.
  const leaving =
    state.step === "signed_out" && pendingAction === "signing_out";
  const wasLeaving = useRef(false);
  useEffect(() => {
    if (wasLeaving.current && !leaving && !error) headingRef.current?.focus();
    wasLeaving.current = leaving;
  }, [leaving, error]);

  // Also on arrival from another page. The notice describes the heading, so both are read.
  useEffect(() => {
    if (justSignedOut) headingRef.current?.focus();
  }, [justSignedOut]);

  // Also one that is there from the start, in place of what was pressed.
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  // There is nothing to sign in to until the session has ended.
  if (leaving)
    return (
      <>
        <h1 className="sr-only">Sign in</h1>
        <p role="status" className={`${TILE_CLASS} w-full text-ink`}>
          {PENDING.signing_out}
        </p>
      </>
    );

  /** What the screen before said about itself does not come along. */
  function go(next: View) {
    setView(next);
    setEmailProblem(null);
    setMoved(true);
    // Not a sign-out that is still to be tried again, or a start that failed.
    if (!needsRetry(latestError)) setReadError(latestError);
  }

  function submitEmail(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const result = validateSignInIdentifier(email);
    setEmailProblem(result.ok ? null : result.error);
    if (!result.ok) return emailRef.current?.focus();
    setEmail(result.value);
    setMoved(true);
    onSignIn({ email: result.value });
  }

  function giveUp() {
    setView(null);
    onBack();
  }

  let notice: ReactNode = null;
  if (statusMessage) notice = statusMessage;
  else if (reason === "user_signed_out")
    notice = (
      <span id={noticeId} className="font-medium">
        <Check size={15} aria-hidden="true" className="mr-1.5 inline" />
        You’re signed out.
      </span>
    );
  else if (reason) {
    const [title, detail] = ENDED[reason];
    notice = (
      <>
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5">{detail}</p>
      </>
    );
  } else if (screen === "email_code" && !busy && !error)
    notice =
      state.step === "verification_required" &&
      state.resendCount > 0 &&
      state.codeStatus === "active"
        ? "New code requested. Check your inbox."
        : null;

  const title = (text: string, intro?: ReactNode) => (
    <Title
      id={headingId}
      introId={introId}
      headingRef={headingRef}
      describedBy={justSignedOut ? noticeId : undefined}
      text={text}
      intro={intro}
    />
  );
  const pending = (...actions: AuthPendingAction[]) =>
    pendingAction && actions.includes(pendingAction)
      ? PENDING[pendingAction]
      : null;
  const changeEmail = () => {
    setView(view ?? "email");
    onBack();
  };

  const passkeyFailed = error?.during === "using_passkey";
  // Elsewhere the button that failed is still there to press again.
  const canRetry = needsRetry(error);

  return (
    <section
      aria-labelledby={headingId}
      // Not while something asks the person, because a screen reader may skip a busy part.
      aria-busy={busy && !statusMessage ? "true" : undefined}
      className={`${TILE_CLASS} w-full min-w-0 text-ink sm:p-8`}
    >
      {/* Both stay on the page, so that what they say later is read out. */}
      <div
        role="status"
        className={
          notice
            ? "mb-5 rounded-2xl bg-soft px-4 py-3 text-sm leading-6 text-ink"
            : "sr-only"
        }
      >
        {notice}
      </div>
      <p role="status" className="sr-only">
        {pendingAction && !statusMessage ? PENDING[pendingAction] : null}
      </p>

      {/* Giving up takes an open question away with it. */}
      <div key={canceled} data-robot-check />

      {error ? (
        <div
          ref={errorRef}
          tabIndex={-1}
          role="alert"
          className={`mb-5 rounded-2xl px-4 py-3 text-sm leading-6 text-ink ${FOCUS} ${
            error.kind === "canceled"
              ? "bg-soft"
              : "border border-warning bg-caution"
          }`}
        >
          <p>{error.message}</p>
          {canRetry ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                // Back where the answer is said, if they went on meanwhile.
                setView(null);
                setMoved(false);
                onRetry();
              }}
              className={`${MAIN_BUTTON} my-2`}
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      {screen === "choose" ? (
        <>
          {title(
            "Sign in",
            passkeyFailed
              ? "Try your passkey again or use email."
              : "Use a passkey on this device or continue with email.",
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setMoved(true);
              onUsePasskey?.();
            }}
            className={`${MAIN_BUTTON} mt-6`}
          >
            <KeyRound size={17} aria-hidden="true" className="shrink-0" />
            {passkeyFailed ? "Try passkey again" : "Sign in with a passkey"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => go("email")}
            className={`${OTHER_BUTTON} mt-2.5`}
          >
            <Mail size={17} aria-hidden="true" className="shrink-0" />
            Continue with email
          </button>
          {passkeyFailed ? null : (
            <div className="mt-3 flex flex-col items-center">
              <button
                type="button"
                disabled={busy}
                onClick={() => go("first")}
                className={LINK}
              >
                First time here?
              </button>
              <PrivacyLink />
            </div>
          )}
        </>
      ) : null}

      {screen === "passkey" ? (
        <>
          {title(
            "Use your passkey",
            "Follow the prompt on your device to finish signing in.",
          )}
          <button
            type="button"
            onClick={(event) => {
              if (secondOfTwo(event)) return;
              setCanceled(canceled + 1);
              onCancelPasskey();
            }}
            className={`${OTHER_BUTTON} mt-6`}
          >
            Cancel
          </button>
        </>
      ) : null}

      {screen === "email" || screen === "first" ? (
        <>
          {onUsePasskey ? (
            <BackButton disabled={busy} onClick={() => go(null)}>
              Back
            </BackButton>
          ) : null}
          {screen === "first"
            ? title(
                "Welcome to aadaa",
                "Use your invited email address. Then we’ll help you set up an authenticator app.",
              )
            : title(
                "Sign in with email",
                "We’ll ask for an email code, then a code from your authenticator app.",
              )}
          <form onSubmit={submitEmail} noValidate className="mt-6">
            <fieldset disabled={busy}>
              <legend className="sr-only">Your address</legend>
              <label htmlFor={emailId} className="block text-sm font-semibold">
                Email address
              </label>
              <input
                ref={emailRef}
                id={emailId}
                type="email"
                inputMode="email"
                autoComplete="email"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                  setEmailProblem(null);
                }}
                aria-required="true"
                aria-invalid={emailProblem ? "true" : undefined}
                aria-describedby={`${introId}${emailProblem ? ` ${emailId}-problem` : ""}`}
                className={`mt-2 block min-h-12 w-full min-w-0 rounded-xl border bg-white px-4 py-2.5 text-base text-ink ${FOCUS} disabled:cursor-not-allowed disabled:text-ink/65 ${
                  emailProblem ? "border-warning" : "border-muted"
                }`}
              />
              {emailProblem ? (
                <p
                  id={`${emailId}-problem`}
                  role="alert"
                  className="mt-2 flex items-start gap-1.5 text-xs font-medium text-warning"
                >
                  <AlertCircle
                    size={14}
                    aria-hidden="true"
                    className="mt-0.5 shrink-0"
                  />
                  {emailProblem}
                </p>
              ) : null}
              <SubmitButton pending={pending("signing_in")}>
                Email me a code
              </SubmitButton>
            </fieldset>
          </form>
          <div className="mt-3 flex flex-col items-center">
            <PrivacyLink />
          </div>
        </>
      ) : null}

      {screen === "email_code" && state.step === "verification_required" ? (
        <>
          <BackButton disabled={busy} onClick={changeEmail}>
            Change email
          </BackButton>
          {title(
            "Check your email",
            <>
              Enter the code for{" "}
              <strong className="font-semibold text-ink">
                {maskEmailForDisplay(state.email)}
              </strong>
              . If none comes, check your spam folder, or try again in a few
              minutes.
            </>,
          )}
          <CodeForm
            // Another code starts with an empty field.
            key={state.resendCount}
            label="Email code"
            legend="Code from the email"
            submit="Continue"
            pending={pending("confirming_verification")}
            validate={validateEmailCode}
            disabled={busy}
            focusFirst
            describedBy={introId}
            refusal={
              state.codeStatus === "invalid"
                ? "That code is wrong or has expired. Check it, or send another code."
                : null
            }
            onSubmit={onVerifyEmailCode}
          />
          <button
            type="button"
            disabled={busy}
            onClick={onResendCode}
            className={`${LINK} mt-3 w-full`}
          >
            {pending("resending_verification") ?? "Send another code"}
          </button>
        </>
      ) : null}

      {screen === "expired" ? (
        <>
          {title(
            "This code expired",
            "Request another email code to continue.",
          )}
          <button
            type="button"
            disabled={busy}
            onClick={onResendCode}
            className={`${MAIN_BUTTON} mt-6`}
          >
            {pending("resending_verification") ? <Spinner /> : null}
            {pending("resending_verification") ?? "Send a new code"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={changeEmail}
            className={`${LINK} mt-3 w-full`}
          >
            Change email
          </button>
        </>
      ) : null}

      {state.step === "authenticator_setup" ? (
        <>
          {title(
            "Set up your authenticator",
            state.setup
              ? "Add aadaa in your authenticator app, then enter the code it shows."
              : "An authenticator app on your phone gives you the second code. Any works, such as Google Authenticator, 1Password or Apple Passwords.",
          )}
          {state.setup ? (
            <AuthenticatorSetupForm
              key={state.setup.id}
              setup={state.setup}
              label="Authenticator code"
              submit="Verify and continue"
              pending={pending("verifying_mfa")}
              disabled={busy}
              refusal={state.codeStatus === "invalid" ? WRONG_CODE : null}
              onSubmit={onConfirmSetup}
            />
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={onStartSetup}
              className={`${MAIN_BUTTON} mt-6`}
            >
              {pending("starting_setup") ? <Spinner /> : null}
              {pending("starting_setup") ?? "Show my QR code"}
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={giveUp}
            className={`${LINK} mt-3 w-full`}
          >
            Cancel setup
          </button>
        </>
      ) : null}

      {state.step === "mfa_challenge" ? (
        <>
          {title(
            "Open your authenticator",
            "Enter the current code for aadaa from your authenticator app.",
          )}
          <CodeForm
            label="Authenticator code"
            legend="Code from the app"
            submit="Sign in"
            pending={pending("verifying_mfa")}
            validate={validateAuthenticatorCode}
            disabled={busy}
            focusFirst
            describedBy={introId}
            refusal={state.codeStatus === "invalid" ? WRONG_CODE : null}
            onSubmit={onVerifyMfa}
          />
          <details className="mt-3 text-sm text-muted">
            <summary
              className={`${LINK} w-full list-none [&::-webkit-details-marker]:hidden`}
            >
              Can’t access your app?
            </summary>
            <p className="pb-2 leading-6">
              If you added a backup authenticator, use its code here. Then
              remove the lost one in Settings. If you have no backup, contact
              the person who invited you. They will check it is you and reset
              it. An email can’t do this.
            </p>
          </details>
          <button
            type="button"
            disabled={busy}
            onClick={giveUp}
            className={`${LINK} w-full`}
          >
            Cancel sign-in
          </button>
        </>
      ) : null}

      {screen === "ready" ? (
        <>
          {title(
            "You’re ready",
            <>
              New here? Go on once the person who invited you says that your
              account is open. In Settings you can then add a backup
              authenticator
              {onUsePasskey ? ", and a passkey after your next sign-in" : null}.
            </>,
          )}
          {/* In place of this page, because Back would only lead here again. */}
          <Link href="/overview" replace className={`${MAIN_BUTTON} mt-6`}>
            Go to Overview
          </Link>
          <Link
            href="/settings#sign-in-methods"
            replace
            className={`${LINK} mt-3 w-full`}
          >
            Review sign-in methods
          </Link>
          <button
            type="button"
            disabled={busy}
            onClick={onSignOut}
            className={`${LINK} w-full`}
          >
            Sign out
          </button>
        </>
      ) : null}
    </section>
  );
}

const WRONG_CODE =
  "That code did not match. Check your authenticator app and try again.";

function Title({
  id,
  introId,
  headingRef,
  describedBy,
  text,
  intro,
}: {
  id: string;
  introId: string;
  headingRef: Ref<HTMLHeadingElement>;
  describedBy?: string;
  text: string;
  intro: ReactNode;
}) {
  return (
    <>
      <h1
        id={id}
        ref={headingRef}
        tabIndex={-1}
        aria-describedby={describedBy}
        className="w-fit rounded-lg text-3xl font-extrabold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-action"
      >
        {text}
      </h1>
      <p id={introId} className="mt-2 text-sm leading-6 text-muted">
        {intro}
      </p>
    </>
  );
}

function BackButton({
  disabled,
  onClick,
  children,
}: {
  disabled: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={(event) => {
        if (!secondOfTwo(event)) onClick();
      }}
      className={`${LINK} -mt-2 mb-1`}
    >
      <ChevronLeft size={16} aria-hidden="true" className="-ml-1 shrink-0" />
      {children}
    </button>
  );
}

function Spinner() {
  return (
    <Loader2
      size={16}
      aria-hidden="true"
      className="shrink-0 motion-safe:animate-spin"
    />
  );
}
