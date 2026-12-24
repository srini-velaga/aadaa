"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ManualAccountsWorkspace } from "../../components/manual-accounts/manual-accounts-workspace";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { Loading, Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { useSession } from "../../session/use-session";
import { privateSource } from "./private";

function SignedInAccounts({ session }: { session: Session }) {
  const [accounts, setAccounts] = useState<ManualAccountRecord[] | null>();
  const [source] = useState(() =>
    privateSource(session, (change) =>
      setAccounts((rows) => rows && change(rows)),
    ),
  );
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    void source
      .loadAccounts()
      .catch(() => null)
      .then((rows) => {
        if (current) setAccounts(rows);
      });
    return () => {
      current = false;
    };
  }, [source, attempt]);

  if (accounts === undefined) return <Loading name="Accounts" />;
  if (accounts === null)
    return (
      <Retry
        name="Accounts"
        retry={() => {
          setAccounts(undefined);
          setAttempt((n) => n + 1);
        }}
      />
    );
  return <ManualAccountsWorkspace accounts={accounts} {...source} />;
}

export function PrivateAccounts({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  if (session && snapshot.sessionId)
    return <SignedInAccounts key={snapshot.sessionId} session={session} />;
  return (
    <p role="status">
      <Link
        href="/sign-in"
        className="inline-flex min-h-11 items-center font-medium underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Sign in
      </Link>{" "}
      to see your accounts.
    </p>
  );
}
