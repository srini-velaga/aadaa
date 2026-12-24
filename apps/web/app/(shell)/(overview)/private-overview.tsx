"use client";

import { card, NetWorthFrame } from "../../components/overview/overview";
import { PendingReports, Reports } from "../../components/overview/reports";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { SignInPrompt } from "../../session/sign-in-prompt";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return {
    source,
    balances: source.loadOverview(),
    flow: source.loadCashFlow(),
    accounts: source.loadAccounts(),
  };
}

function SignedInOverview({ session }: { session: Session }) {
  const reports = useFirstLoad(session, load);
  return reports ? <Reports {...reports} signedIn /> : <PendingReports />;
}

export function PrivateOverview({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInOverview key={snapshot.sessionId} session={session} />;
  // The same placeholder as while loading, so that nothing moves in between.
  if (!snapshot.flow && !snapshot.error) return <PendingReports />;
  return (
    <NetWorthFrame>
      <div className={card}>
        {snapshot.flow ? (
          <SignInPrompt subject="overview" />
        ) : (
          <SessionStatus error={snapshot.error} />
        )}
      </div>
    </NetWorthFrame>
  );
}
