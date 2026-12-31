"use client";

import { lazy, Suspense } from "react";
import {
  InvestmentsTitle,
  LoadingInvestments,
} from "../../components/investments/accounts";
import { Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";

// Loaded only for someone who is signed in, so the demo never gets the bank code.
const SignedInInvestments = lazy(() =>
  import("./signed-in-investments").catch(() => ({ default: NotLoaded })),
);

function NotLoaded() {
  return (
    <>
      <InvestmentsTitle />
      <Retry name="Investments" retry={() => window.location.reload()} />
    </>
  );
}

export function PrivateInvestments({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return (
      <Suspense
        fallback={
          <>
            <InvestmentsTitle />
            <LoadingInvestments announce={false} />
          </>
        }
      >
        <SignedInInvestments key={snapshot.sessionId} session={session} />
      </Suspense>
    );
  return (
    <>
      <InvestmentsTitle />
      <SessionStatus error={snapshot.error} />
    </>
  );
}
