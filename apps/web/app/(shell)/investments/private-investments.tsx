"use client";

import { InvestmentAccounts } from "../../components/investments/accounts";
import { Loading } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { SignInPrompt } from "../../session/sign-in-prompt";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return { source, accounts: source.loadInvestments() };
}

function SignedInInvestments({ session }: { session: Session }) {
  const investments = useFirstLoad(session, load);
  return investments ? (
    <InvestmentAccounts {...investments} signedIn />
  ) : (
    <Loading name="Investments" announce={false} />
  );
}

export function PrivateInvestments({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInInvestments key={snapshot.sessionId} session={session} />;
  return <SignInPrompt subject="investments" />;
}
