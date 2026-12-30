"use client";

import { useEffect } from "react";
import { AuthPanel } from "../components/auth/auth-panel";
import type { SignInConfig } from "../session/config";
import { supportsPasskeys } from "../session/device";
import { SessionStatus } from "../session/session-status";
import { useSession } from "../session/use-session";

/** The steps from an email address to a session, and signing out again. */
export default function SignInSteps({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  useEffect(() => () => session?.hideSetup(), [session]);
  if (!snapshot.flow || !session)
    return <SessionStatus error={snapshot.error} />;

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
      onBackToSignIn={() => void session.back()}
      onRetry={session.retry}
      onSignOut={session.signOut}
    />
  );
}
