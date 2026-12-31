"use client";

import { useEffect } from "react";
import { AuthPanel } from "../components/auth/auth-panel";
import type { SignInConfig } from "../session/config";
import { supportsPasskeys } from "../session/device";
import { SessionStatus } from "../session/session-status";
import { useSession } from "../session/use-session";

/** The steps from an email address or a passkey to a session. */
export default function SignInSteps({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  useEffect(() => () => session?.hideSetup(), [session]);
  if (!snapshot.flow || !session)
    return (
      <>
        <h1 className="sr-only">Sign in</h1>
        <SessionStatus error={snapshot.error} />
      </>
    );

  return (
    <AuthPanel
      state={snapshot.flow}
      pendingAction={snapshot.pendingAction}
      error={snapshot.error}
      statusMessage={snapshot.statusMessage}
      onSignIn={(input) => void session.signIn(input)}
      onUsePasskey={
        config.passkeys && supportsPasskeys()
          ? () => void session.usePasskey()
          : undefined
      }
      onCancelPasskey={session.cancelPasskey}
      onResendCode={() => void session.resendCode()}
      onVerifyEmailCode={(code) => void session.verifyEmail(code)}
      onStartSetup={() => void session.startSetup()}
      onConfirmSetup={(code) => void session.confirmSetup(code)}
      onVerifyMfa={(code) => void session.verifyMfa(code)}
      onRetry={() => void session.retry()}
      onBack={() => void session.back()}
      onSignOut={() => void session.signOut()}
    />
  );
}
