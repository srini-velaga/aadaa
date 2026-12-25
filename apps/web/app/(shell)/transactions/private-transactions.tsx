"use client";

import { useAnswer } from "../../components/report";
import {
  MonthlySpending,
  PendingSpending,
  useSpending,
} from "../../components/spending/monthly-spending";
import { loadSpending } from "../../components/spending/source";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import type { SignInConfig } from "../../session/config";
import { SessionStatus } from "../../session/session-status";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { categories } from "./filters";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  return {
    source,
    accounts: source.loadAccounts(),
    spending: loadSpending(source),
  };
}

function Pending() {
  return (
    <>
      <PendingSpending />
      <p role="status" className="mt-8">
        Loading transactions…
      </p>
    </>
  );
}

function Loaded({ source, accounts, spending }: ReturnType<typeof load>) {
  const names = useAnswer(accounts);
  const { refresh, ...monthly } = useSpending(source, spending);
  // Both changes can move money in or out of a month, so its figures are read again.
  const thenRefresh =
    <Input, Result extends { ok: boolean }>(
      update: (input: Input) => Promise<Result>,
    ) =>
    async (input: Input) => {
      let refused = false;
      try {
        const result = await update(input);
        refused = !result.ok;
        return result;
      } finally {
        // A lost answer throws, and the change may have been saved.
        if (!refused) refresh();
      }
    };
  return (
    <>
      <MonthlySpending {...monthly} accounts={names ?? null} signedIn />
      <div className="mt-8">
        {names === undefined ? (
          <p role="status">Loading transactions…</p>
        ) : (
          // Filters stay out of the address, which browsers and servers keep a record of.
          <TransactionExplorer
            accounts={names}
            categories={categories}
            onLoadPage={source.loadPage}
            onUpdateCategory={thenRefresh(source.updateCategory)}
            onUpdateLeftOut={thenRefresh(source.updateLeftOut)}
          />
        )}
      </div>
    </>
  );
}

function SignedInTransactions({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : <Pending />;
}

export function PrivateTransactions({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInTransactions key={snapshot.sessionId} session={session} />;
  if (snapshot.error) return <SessionStatus error={snapshot.error} />;
  // The same placeholder as while loading, so that nothing moves in between.
  return <Pending />;
}
