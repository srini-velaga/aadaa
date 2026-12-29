"use client";

import { useEffect, useRef } from "react";
import { AuthPanel } from "../components/auth/auth-panel";
import type { SignInConfig } from "../session/config";
import { supportsPasskeys } from "../session/device";
import { SessionStatus } from "../session/session-status";
import { useSession } from "../session/use-session";

/** The steps from an email address to a session, and signing out again. */
export default function SignInSteps({
  config,
  onSignedOut,
  leaving = false,
}: {
  config: SignInConfig;
  /** Runs once a sign-out is confirmed, unless the person has left by then. */
  onSignedOut?: () => void;
  /** Set where the sign-out began before these steps were on the page. */
  leaving?: boolean;
}) {
  const onPage = useRef(false);
  const signingOut = useRef(leaving);
  const { snapshot, session } = useSession(config);
  useEffect(() => () => session?.hideSetup(), [session]);
  useEffect(() => {
    onPage.current = true;
    return () => {
      onPage.current = false;
    };
  }, []);
  if (!snapshot.flow || !session)
    return <SessionStatus error={snapshot.error} />;

  async function thenLeave(work: () => Promise<void>) {
    await work();
    // Giving up on the code ends a session too, but stays here.
    if (!signingOut.current) return;
    const { flow, pendingAction, error } = session!.getSnapshot();
    const ended = flow?.step === "signed_out" && flow.reason;
    if (ended !== "user_signed_out" || pendingAction || error) return;
    if (onPage.current) onSignedOut?.();
  }

  return (
    <AuthPanel
      live
      state={snapshot.flow}
      pendingAction={snapshot.pendingAction}
      error={snapshot.error}
      statusMessage={snapshot.statusMessage}
      onSignIn={session.signIn}
      onUsePasskey={
        config.passkeys && supportsPasskeys() ? session.usePasskey : undefined
      }
      onResendVerification={session.resendCode}
      onVerifyEmailCode={session.verifyEmail}
      onStartSetup={session.startSetup}
      onConfirmSetup={session.confirmSetup}
      onVerifyMfa={session.verifyMfa}
      onBackToSignIn={() => {
        signingOut.current = false;
        void session.back();
      }}
      onRetry={() => thenLeave(session.retry)}
      onSignOut={() => {
        signingOut.current = true;
        return thenLeave(session.signOut);
      }}
    />
  );
}
