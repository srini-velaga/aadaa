"use client";

import { useState } from "react";
import { ImportLink } from "../../components/csv-import/import-link";
import { useTransferAnswers } from "../../components/overview/transfers";
import { NeedsReview } from "../../components/overview/needs-review";
import { CategoryList } from "../../components/category-list";
import { Retry, useAnswer, useRequest } from "../../components/report";
import {
  MonthlySpending,
  PendingSpending,
  useSpending,
} from "../../components/spending/monthly-spending";
import { loadSpending } from "../../components/spending/source";
import { EMPTY_TRANSACTION_FILTERS } from "../../components/transactions/transactions.filters";
import { TransactionExplorer } from "../../components/transactions/transaction-explorer";
import { SECONDARY_BUTTON_CLASS } from "../../components/transactions/transactions.styles";
import type { AnswerCardResult } from "../../components/transactions/transactions.types";
import type { SignInConfig } from "../../session/config";
import { readPrivate } from "../../session/read";
import { SessionStatus } from "../../session/session-status";
import type { Session } from "../../session/session";
import { useFirstLoad } from "../../session/use-first-load";
import { useSession } from "../../session/use-session";
import { payment } from "../accounts/handover";
import { loadRecurring } from "../overview/recurring/private";
import { takeOver } from "./handover";
import {
  ownCategorySource,
  useOwnCategories,
  withNames,
} from "./own-categories";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  const own = ownCategorySource(session);
  const initial = own.list();
  const { flow, month } = loadSpending(source);
  const review = () =>
    readPrivate(session, (api, options) => api.GET("/v1/review", options));
  return {
    source,
    review: { initial: review(), load: review },
    recurring: {
      initial: loadRecurring(session),
      load: () => loadRecurring(session),
      open: (id: string) => payment.send(session, id),
    },
    filters: takeOver(session),
    accounts: source.loadAccounts(),
    own: { source: own, initial },
    spending: {
      flow: withNames(flow, initial),
      month: withNames(month, initial),
    },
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

function Loaded({
  source,
  filters,
  accounts,
  own,
  spending,
  recurring,
  review,
}: ReturnType<typeof load>) {
  const names = useAnswer(accounts);
  const { ready, failed, retry, categories, add } = useOwnCategories(
    own.source,
    own.initial,
  );
  const { refresh, ...monthly } = useSpending(source, spending);
  const repeating = useRequest(recurring.initial, recurring.load);
  const questions = useRequest(review.initial, review.load);
  const open = useAnswer(questions.request);
  const answers = useTransferAnswers(source.answerTransfer, (saved) => {
    refresh(saved);
    repeating.refresh(saved);
    questions.refresh(saved);
  });
  // For the list below, which shows what an answer about a card changed.
  const [answeredCard, setAnsweredCard] = useState<AnswerCardResult>();
  const list = useAnswer(repeating.request);
  // Each change can move money in or out of a month, so its figures are read again.
  const thenRefresh =
    <Input, Result>(update: (input: Input) => Promise<Result>) =>
    async (input: Input) => {
      try {
        return await update(input);
      } finally {
        // Even after a failure, because the change may have been saved without an answer.
        refresh();
        repeating.refresh(true);
        questions.refresh(true);
      }
    };
  return (
    <CategoryList value={categories}>
      <div className="relative">
        <MonthlySpending {...monthly} accounts={names ?? null} signedIn />
        {/* Beside the page's title, and below the scene on phones. */}
        <div className="mt-4 flex *:grow sm:absolute sm:right-0 sm:bottom-full sm:mt-0 sm:pb-5">
          <ImportLink className={SECONDARY_BUTTON_CLASS} />
        </div>
        <div className="mt-8 space-y-6">
          {failed && <Retry name="Your own categories" retry={retry} />}
          {open === null && (
            <Retry
              name="Questions to review"
              retry={questions.retry}
              refreshed={questions.refreshed}
            />
          )}
          {open && (
            <NeedsReview
              review={open}
              accounts={names ?? null}
              answers={answers}
              onAnswerCard={thenRefresh(async (input) => {
                const result = await source.answerCard(input);
                setAnsweredCard(result);
                return result;
              })}
            />
          )}
          {names === undefined || !ready ? (
            <p role="status">Loading transactions…</p>
          ) : (
            // Filters stay out of the address, which browsers and servers keep a record of.
            <TransactionExplorer
              accounts={names}
              categories={categories}
              onLoadPage={source.loadPage}
              recurring={list}
              onOpenPayment={recurring.open}
              initialFilters={filters}
              startAtResults={filters !== EMPTY_TRANSACTION_FILTERS}
              onAddCategory={add}
              onUpdateCategory={thenRefresh(source.updateCategory)}
              onUpdateLeftOut={thenRefresh(source.updateLeftOut)}
              onAnswerCard={thenRefresh(source.answerCard)}
              onDownload={source.download}
              onAnswerTransfer={answers?.answerElsewhere}
              changed={answers?.changed}
              answeredCard={answeredCard}
              rules={{
                preview: source.previewRule,
                save: thenRefresh(source.saveRule),
              }}
            />
          )}
        </div>
      </div>
    </CategoryList>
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
