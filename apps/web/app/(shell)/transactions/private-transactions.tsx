"use client";

import { useState } from "react";
import { ImportLink } from "../../components/csv-import/import-link";
import { useTransferAnswers } from "../../components/overview/transfers";
import {
  NeedsReview,
  useReviewQueue,
} from "../../components/overview/needs-review";
import { CategoryList } from "../../components/category-list";
import { Retry, useAnswer, useRequest } from "../../components/report";
import { EMPTY_TRANSACTION_FILTERS } from "../../components/transactions/transactions.filters";
import { PendingTransactions } from "../../components/transactions/transaction-results";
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
import { billSource } from "../overview/recurring/bills";
import { loadRecurring } from "../overview/recurring/private";
import { takeOver } from "./handover";
import { ownCategorySource, useOwnCategories } from "./own-categories";
import { privateSource } from "./private";

function load(session: Session) {
  const source = privateSource(session);
  const own = ownCategorySource(session);
  const initial = own.list();

  const review = () =>
    readPrivate(session, (api, options) => api.GET("/v1/review", options));
  return {
    source,
    bills: billSource(session),
    review: { initial: review(), load: review },
    recurring: {
      initial: loadRecurring(session),
      load: () => loadRecurring(session),
      open: (id: string) => payment.send(session, id),
    },
    filters: takeOver(session),
    accounts: source.loadAccounts(),
    own: { source: own, initial },
  };
}

function Loaded({
  source,
  filters,
  accounts,
  own,
  recurring,
  bills,
  review,
}: ReturnType<typeof load>) {
  const names = useAnswer(accounts);
  const { ready, failed, retry, categories, add } = useOwnCategories(
    own.source,
    own.initial,
  );

  const repeating = useRequest(recurring.initial, recurring.load);
  const questions = useRequest(review.initial, review.load);
  const answers = useTransferAnswers(source.answerTransfer, (saved) => {
    repeating.refresh(saved);
    questions.refresh(saved);
  });
  const { open, place } = useReviewQueue(
    useAnswer(questions.request),
    answers?.answered,
  );
  // For the list below, which shows what an answer about a card changed.
  const [answeredCard, setAnsweredCard] = useState<AnswerCardResult>();
  const list = useAnswer(repeating.request);
  // A change can affect both the questions and recurring payments.
  const thenRefresh =
    <Input, Result>(update: (input: Input) => Promise<Result>) =>
    async (input: Input) => {
      try {
        return await update(input);
      } finally {
        // Even after a failure, because the change may have been saved without an answer.
        repeating.refresh(true);
        questions.refresh(true);
      }
    };
  return (
    <CategoryList value={categories}>
      <div className="space-y-4">
        {failed && <Retry name="Your own categories" retry={retry} />}
        {names === undefined || !ready ? (
          <PendingTransactions />
        ) : (
          // Filters stay out of the address, which browsers and servers keep a record of.
          <TransactionExplorer
            importLink={<ImportLink className={SECONDARY_BUTTON_CLASS} />}
            reviewCount={
              open ? open.cards.length + open.transfers.length : undefined
            }
            retryRecurring={repeating.retry}
            review={
              <div ref={place}>
                {open === undefined && <p role="status">Loading questions…</p>}
                {open === null && (
                  <Retry
                    name="Questions to review"
                    retry={questions.retry}
                    refreshed={questions.refreshed}
                  />
                )}
                {open && (
                  <NeedsReview
                    queue
                    showEmpty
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
              </div>
            }
            accounts={names}
            categories={categories}
            onLoadPage={source.loadPage}
            recurring={list}
            onOpenPayment={recurring.open}
            bills={{
              preview: bills.preview,
              save: thenRefresh(bills.save),
              remove: thenRefresh(bills.remove),
            }}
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
            selection={{
              preview: source.previewSelection,
              save: thenRefresh(source.saveSelection),
            }}
            rules={{
              preview: source.previewRule,
              save: thenRefresh(source.saveRule),
            }}
          />
        )}
      </div>
    </CategoryList>
  );
}

function SignedInTransactions({ session }: { session: Session }) {
  const loaded = useFirstLoad(session, load);
  return loaded ? <Loaded {...loaded} /> : <PendingTransactions />;
}

export function PrivateTransactions({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // The key drops everything on screen when the session changes.
  if (session && snapshot.sessionId)
    return <SignedInTransactions key={snapshot.sessionId} session={session} />;
  if (snapshot.error) return <SessionStatus error={snapshot.error} />;
  // The same placeholder as while loading, so that nothing moves in between.
  return <PendingTransactions />;
}
