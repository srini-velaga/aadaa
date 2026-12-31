"use client";

import { ArrowLeft, Plus } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, type ComponentProps } from "react";
import { flushSync } from "react-dom";
import { useAccountsSheet } from "../../components/accounts/sheet-state";
import { CategoryList } from "../../components/category-list";
import { PendingReports, Reports } from "../../components/overview/reports";
import { fitHistory } from "../../components/overview/history-range";
import { Loading, Retry } from "../../components/report";
import { Sheet } from "../../components/sheet";
import { SECONDARY_BUTTON_CLASS } from "../../components/transactions/transactions.styles";
import type { SignInConfig } from "../../session/config";
import { recordPage } from "../../session/record-page";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { readPrivate } from "../../session/read";
import { useOwnCategories } from "../transactions/own-categories";
import { loadYear, loadReports } from "./private";

// Loaded only for someone who is signed in, so the demo never gets the bank code.
const SignedInAccounts = lazy(() =>
  import("../accounts/signed-in-accounts").catch(() => ({
    default: NotLoaded,
  })),
);

function NotLoaded() {
  const { setBanks } = useAccountsSheet()!;
  // Overview must not go on waiting for the banks.
  useEffect(
    () => setBanks({ list: null, refusal: null, expected: false }),
    [setBanks],
  );
  return <Retry name="Accounts" retry={() => window.location.reload()} />;
}

/** Adding and managing accounts, over the page that they are on. */
function AccountsSheet({
  session,
  ...overview
}: Pick<
  ComponentProps<typeof SignedInAccounts>,
  "session" | "onOverview" | "onChanged"
>) {
  const sheet = useAccountsSheet()!;
  const title = useRef<HTMLHeadingElement>(null);
  const adding = sheet.way !== null;
  // It was a page of its own, and still counts as one of the pages that are used.
  useEffect(
    () => (sheet.open ? recordPage(session, "/accounts") : undefined),
    [sheet.open, session],
  );
  return (
    <Sheet
      open={sheet.open}
      title={adding ? "Add account" : "Manage accounts"}
      titleRef={title}
      onClose={sheet.close}
      back={
        sheet.way === "ask" && !sheet.direct ? (
          <button
            type="button"
            onClick={() => {
              flushSync(() => sheet.setWay(null));
              title.current?.focus();
            }}
            className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full pr-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <ArrowLeft size={16} aria-hidden />
            Manage accounts
          </button>
        ) : null
      }
      action={
        adding ? null : (
          <button
            type="button"
            onClick={() => {
              flushSync(() => sheet.setWay("ask"));
              title.current?.focus();
            }}
            className={SECONDARY_BUTTON_CLASS}
          >
            <Plus size={16} aria-hidden />
            Add account
          </button>
        )
      }
    >
      {sheet.visited && (
        <Suspense fallback={<Loading name="Accounts" />}>
          <SignedInAccounts
            session={session}
            sheet={sheet}
            titleRef={title}
            {...overview}
          />
        </Suspense>
      )}
    </Sheet>
  );
}

function load(session: Session) {
  const { own, reports } = loadReports(session);
  async function count() {
    const review = await readPrivate(session, (api, options) =>
      api.GET("/v1/review", options),
    );
    return review ? review.transfers.length + review.cards.length : null;
  }
  return {
    own,
    session,
    reports: {
      ...reports,
      balances: fitHistory(
        loadYear(reports.source),
        reports.source.loadOverview,
      ),
      recent: reports.source.loadRecent(),
      review: { initial: count(), load: count },
    },
  };
}

function Loaded({ own, session, reports }: ReturnType<typeof load>) {
  const { failed, retry, categories } = useOwnCategories(
    own.source,
    own.initial,
  );
  return (
    <CategoryList value={categories}>
      {failed && <Retry name="Your own categories" retry={retry} />}
      <Reports
        {...reports}
        signedIn
        accountsSheet={(onChanged, accounts) => (
          <AccountsSheet
            session={session}
            onOverview={accounts}
            onChanged={onChanged}
          />
        )}
      />
    </CategoryList>
  );
}

function SignedInOverview({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : <PendingReports />;
}

export function PrivateOverview({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInOverview key={snapshot.sessionId} session={session} />;
  // The same placeholder as while loading, so that nothing moves in between.
  return <PendingReports />;
}
