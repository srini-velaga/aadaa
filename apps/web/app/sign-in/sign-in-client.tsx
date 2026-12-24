"use client";

import { useEffect } from "react";
import Link from "next/link";
import { AuthPanel } from "../components/auth/auth-panel";
import { Authenticators } from "../components/auth/authenticators";
import type { SignInConfig } from "../session/config";
import { SessionStatus } from "../session/session-status";
import { useSession } from "../session/use-session";

export function SignInClient({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  useEffect(() => () => session?.hideSetup(), [session]);
  if (!snapshot.flow || !session)
    return <SessionStatus error={snapshot.error} />;
  return (
    <>
      <AuthPanel
        live
        state={snapshot.flow}
        pendingAction={snapshot.pendingAction}
        error={snapshot.error}
        statusMessage={snapshot.statusMessage}
        onSignIn={session.signIn}
        onResendVerification={session.resendCode}
        onVerifyEmailCode={session.verifyEmail}
        onStartSetup={session.startSetup}
        onConfirmSetup={session.confirmSetup}
        onVerifyMfa={session.verifyMfa}
        onBackToSignIn={() => void session.back()}
        onRetry={session.retry}
        onSignOut={session.signOut}
      />
      {snapshot.sessionId ? (
        <Authenticators
          key={snapshot.sessionId}
          actions={session.authenticators}
        />
      ) : null}
      <p className="mt-5 text-center text-sm">
        <Link
          href="/transactions"
          className="font-medium underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          {snapshot.sessionId ? "See your transactions" : "Back to aadaa"}
        </Link>
      </p>
    </>
  );
}
