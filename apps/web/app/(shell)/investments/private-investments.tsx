"use client";

import { lazy, Suspense } from "react";
import { Loading, Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import { SessionStatus } from "../../session/session-status";
import { SignInPrompt } from "../../session/sign-in-prompt";
import { useSession } from "../../session/use-session";

// Loaded only for someone who is signed in, so the demo never gets the bank code.
const SignedInInvestments = lazy(() =>
  import("./signed-in-investments").catch(() => ({ default: NotLoaded })),
);

function NotLoaded() {
  return <Retry name="Investments" retry={() => window.location.reload()} />;
}

export function PrivateInvestments({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return (
      <Suspense fallback={<Loading name="Investments" announce={false} />}>
        <SignedInInvestments key={snapshot.sessionId} session={session} />
      </Suspense>
    );
  return <SignInPrompt subject="investments" />;
}
