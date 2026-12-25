"use client";

import { PendingReports, Reports } from "../../components/overview/reports";
import { firstMonth, thisMonth, YEAR } from "../../components/overview/period";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return {
    source,
    // The same months as cash flow, which ends with the latest transaction. That is
    // nearly always this month, and otherwise the reports ask again.
    balances: source.loadOverview({
      start: firstMonth(YEAR, thisMonth()) + "-01",
    }),
    flow: source.loadCashFlow(),
    accounts: source.loadAccounts(),
    latest: source.loadLatest(),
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
  return <PendingReports />;
}
