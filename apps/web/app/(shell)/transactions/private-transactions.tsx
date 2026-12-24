"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import type { TransactionAccountOption } from "../../components/transactions/transactions.types";
import type { SignInConfig } from "../../session/config";
import { SessionStatus } from "../../session/session-status";
import type { Session } from "../../session/session";
import { useSession } from "../../session/use-session";
import { categories } from "./filters";
import { privateSource } from "./private";

function SignedInTransactions({ session }: { session: Session }) {
  const [source] = useState(() => privateSource(session));
  const [accounts, setAccounts] = useState<
    TransactionAccountOption[] | null | undefined
  >(undefined);
  useEffect(() => {
    let current = true;
    void source.loadAccounts().then((loaded) => {
      if (current) setAccounts(loaded);
    });
    return () => {
      current = false;
    };
  }, [source]);

  if (accounts === undefined) return <p role="status">Loading transactions…</p>;
  // Filters stay out of the address, which browsers and servers keep a record of.
  return (
    <TransactionExplorer
      accounts={accounts}
      categories={categories}
      onLoadPage={source.loadPage}
      onUpdateCategory={source.updateCategory}
      onUpdateLeftOut={source.updateLeftOut}
    />
  );
}

export function PrivateTransactions({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInTransactions key={snapshot.sessionId} session={session} />;
  return (
    <p role="status">
      <Link
        href="/sign-in"
        className="font-medium underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Sign in
      </Link>{" "}
      to see your transactions.
    </p>
  );
}
