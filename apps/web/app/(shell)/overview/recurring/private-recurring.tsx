"use client";
import { CategoryList } from "../../../components/category-list";
import {
  PendingPayments,
  RecurringReport,
} from "../../../components/overview/recurring";
import { Retry } from "../../../components/report";
import type { SignInConfig } from "../../../session/config";
import type { Session } from "../../../session/session";
import { useFirstLoad } from "../../../session/use-first-load";
import { useSession } from "../../../session/use-session";
import { payment } from "../../accounts/handover";
import {
  ownCategorySource,
  useOwnCategories,
  withNames,
} from "../../transactions/own-categories";
import { recurringSource } from "./private";
function load(session: Session) {
  const own = ownCategorySource(session);
  const names = own.list();
  const source = recurringSource(session);
  return {
    own,
    names,
    source,
    initial: withNames(source.load(), names),
    selected: payment.take(session),
  };
}
function Loaded({ own, names, ...props }: ReturnType<typeof load>) {
  const { categories, failed, retry } = useOwnCategories(own, names);
  return (
    <CategoryList value={categories}>
      {failed && <Retry name="Your own categories" retry={retry} />}
      <RecurringReport {...props} />
    </CategoryList>
  );
}
function SignedIn({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : <PendingPayments />;
}
export function PrivateRecurring({ config }: { config: SignInConfig }) {
  const { session, snapshot } = useSession(config);
  return session && snapshot.sessionId ? (
    <SignedIn session={session} key={snapshot.sessionId} />
  ) : (
    <PendingPayments />
  );
}
