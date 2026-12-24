"use client";

import Link from "next/link";
import { AuthPanel } from "../components/auth/auth-panel";
import type { SignInConfig } from "../session/config";
import { useSession } from "../session/use-session";

export function SignInClient({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow || !session)
    return <p role="status">Checking your session…</p>;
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
        onVerifyMfa={session.verifyMfa}
        onBackToSignIn={() => void session.back()}
        onRetry={session.retry}
        onSignOut={session.signOut}
      />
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
