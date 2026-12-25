"use client";

import { lazy, Suspense } from "react";
import { Loading, Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";

// Loaded only for someone who is signed in, so the demo never gets the bank code.
const SignedInAccounts = lazy(() =>
  import("./signed-in-accounts").catch(() => ({ default: NotLoaded })),
);

function NotLoaded() {
  return <Retry name="Accounts" retry={() => window.location.reload()} />;
}

export function PrivateAccounts({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (session && snapshot.sessionId)
    return (
      <Suspense fallback={<Loading name="Accounts" />}>
        <SignedInAccounts key={snapshot.sessionId} session={session} />
      </Suspense>
    );
  return <SessionStatus error={snapshot.error} />;
}
