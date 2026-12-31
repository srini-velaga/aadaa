"use client";

import { CategoryList } from "../../components/category-list";
import { Retry } from "../../components/report";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { loadReports } from "../overview/private";
import { useOwnCategories } from "../transactions/own-categories";
import { PendingTrends, Trends } from "./trends";

function loadTrends(session: Session) {
  const { own, reports } = loadReports(session);
  return { own, reports: { ...reports, pace: reports.source.loadPace() } };
}

function Loaded({ own, reports }: ReturnType<typeof loadTrends>) {
  const { ready, failed, retry, refresh, categories } = useOwnCategories(
    own.source,
    own.initial,
  );
  return (
    <CategoryList value={categories}>
      {failed && <Retry name="Your own categories" retry={retry} />}
      {ready ? <Trends {...reports} onReturn={refresh} /> : <PendingTrends />}
    </CategoryList>
  );
}

function SignedIn({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, loadTrends);
  return loaded ? <Loaded {...loaded} /> : <PendingTrends />;
}

export function PrivateTrends({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  return session && snapshot.sessionId ? (
    <SignedIn key={snapshot.sessionId} session={session} />
  ) : (
    <PendingTrends />
  );
}
