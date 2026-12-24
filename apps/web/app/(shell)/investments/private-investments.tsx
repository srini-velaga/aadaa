"use client";

import { useState } from "react";
import { InvestmentAccounts } from "../../components/investments/accounts";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { SignInPrompt } from "../../session/sign-in-prompt";
import { useSession } from "../../session/use-session";
import { privateSource } from "./private";

function SignedInInvestments({ session }: { session: Session }) {
  const [investments] = useState(() => {
    const source = privateSource(session);
    return { source, accounts: source.loadInvestments() };
  });
  return <InvestmentAccounts {...investments} signedIn />;
}

export function PrivateInvestments({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInInvestments key={snapshot.sessionId} session={session} />;
  return <SignInPrompt subject="investments" />;
}
