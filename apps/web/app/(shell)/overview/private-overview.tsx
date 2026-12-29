"use client";

import { CategoryList } from "../../components/category-list";
import { PendingReports, Reports } from "../../components/overview/reports";
import { Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { readPrivate } from "../../session/read";
import { useOwnCategories } from "../transactions/own-categories";
import { loadYear, loadReports } from "./private";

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
    reports: {
      ...reports,
      balances: loadYear(reports.source),
      review: { initial: count(), load: count },
    },
  };
}

function Loaded({ own, reports }: ReturnType<typeof load>) {
  const { failed, retry, categories } = useOwnCategories(
    own.source,
    own.initial,
  );
  return (
    <CategoryList value={categories}>
      {failed && <Retry name="Your own categories" retry={retry} />}
      <Reports {...reports} signedIn />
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
