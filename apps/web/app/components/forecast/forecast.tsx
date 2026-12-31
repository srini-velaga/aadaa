"use client";

import { ChevronRight } from "lucide-react";
import { useCallback, useState } from "react";
import { CashAheadTile } from "../cash-ahead/cash-ahead";
import type { Accounts } from "../cash-ahead/model";
import { useAnswers } from "../cash-flow-view/requests";
import { SavingsGoals } from "../goals/goals";
import { MonthlyPlanTile } from "../monthly-plan/monthly-plan";
import type { OverviewSource } from "../overview/reports";
import { FailedTile, LoadingTile } from "../overview/tile";
import type { Paydays } from "../paydays/draft";
import { ExpectedIncome } from "../paydays/expected-income";
import { Retry } from "../report";
import { Estimate } from "./estimate";
import { Bills, billsSoon, UPCOMING, UpcomingTile } from "./upcoming";

type Source = Pick<
  OverviewSource,
  | "loadAhead"
  | "loadRecurring"
  | "loadAheadMonth"
  | "openPayment"
  | "openTransactions"
  | "cashAhead"
  | "paydays"
  | "goals"
  | "monthlyPlan"
>;
const column = "flex min-w-0 flex-col gap-4";

/**
 * What is ahead. The estimate of a month and the balance of one account are apart, and
 * each part loads, fails and stays away by itself.
 */
export function Forecast({
  source,
  accounts,
  first,
  onArrived,
}: {
  source: Source;
  accounts: Accounts;
  /** The account from which the page was opened. */
  first?: string;
  onArrived: () => void;
}) {
  const ahead = useAnswers("Estimate", source.loadAhead);
  const payments = useAnswers("Scheduled bills", source.loadRecurring);
  const [income, setIncome] = useState<Paydays>();
  // Counts the changes of paydays, which the projected balance uses.
  const [paydays, countPaydays] = useState(0);
  const paydaysChanged = useCallback(() => countPaydays((n) => n + 1), []);
  // The same for all that the monthly plan uses.
  const [planned, countPlanned] = useState(0);
  const planChanged = useCallback(() => countPlanned((n) => n + 1), []);
  // One part can have tiles in both columns, so they are given their places.
  const [warning, setWarning] = useState<HTMLElement | null>(null);
  const [upcoming, setUpcoming] = useState<HTMLElement | null>(null);
  const [confirmed, setConfirmed] = useState<HTMLElement | null>(null);
  const [planning, openPlanning] = useState(false);
  const { openPayment: open, cashAhead } = source;
  const recurring = payments.answer ?? undefined;
  const bills = recurring ? (
    <Bills soon={billsSoon(recurring, !open)} open={open} />
  ) : (
    payments.answer === null && (
      <Retry name="Scheduled bills" retry={payments.retry} />
    )
  );
  const estimate =
    ahead.answer === undefined ? (
      <LoadingTile name="Estimate" />
    ) : ahead.answer ? (
      <Estimate
        ahead={ahead.answer}
        bills={!recurring || recurring.payments.length > 0}
        income={income}
        open={open}
        loadMonth={source.loadAheadMonth}
      />
    ) : (
      <FailedTile name="Estimate">
        <Retry name="Estimate" retry={ahead.retry} />
      </FailedTile>
    );
  // Without an estimate, what is known comes first.
  const late = !!ahead.answer && !ahead.answer.expected;
  return (
    <section aria-label="Forecast" className="space-y-4 wrap-anywhere">
      <div ref={setWarning} className="empty:hidden" />
      <div className="grid items-start gap-4 min-[700px]:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <div className={column}>
          {!late && estimate}
          {cashAhead && (
            <CashAheadTile
              key="balance"
              source={cashAhead}
              accounts={accounts}
              first={first}
              onArrived={onArrived}
              version={paydays}
              onChange={planChanged}
              warning={warning}
              upcoming={upcoming}
              recurring={recurring}
              open={open}
              bills={bills}
            />
          )}
          {late && estimate}
        </div>
        <div className={column}>
          {source.paydays && (
            <ExpectedIncome
              source={source.paydays}
              accounts={accounts}
              onOpen={source.openTransactions}
              onChange={paydaysChanged}
              onList={setIncome}
              confirmed={confirmed}
            />
          )}
          {!cashAhead && payments.answer === undefined && (
            <LoadingTile name={UPCOMING} announce={false} />
          )}
          {!cashAhead && bills && (
            <UpcomingTile recurring={recurring} open={open}>
              {bills}
            </UpcomingTile>
          )}
          <div ref={setUpcoming} className="empty:hidden" />
          <div ref={setConfirmed} className="empty:hidden" />
        </div>
      </div>
      {(source.goals || source.monthlyPlan) && (
        <details
          className="group/plan"
          onToggle={({ currentTarget }) => {
            // Read once someone wants it. A form that is open stays when it is closed.
            if (currentTarget.open) openPlanning(true);
          }}
        >
          <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-[1.75rem] bg-white p-5 focus-visible:outline-2 focus-visible:outline-offset-2 sm:px-7">
            <span>
              <span className="block text-xl font-bold tracking-tight">
                Planning
              </span>
              <span className="block text-sm text-muted">
                Optional · Savings goals and a monthly plan
              </span>
            </span>
            <ChevronRight
              aria-hidden
              size={20}
              className="shrink-0 text-muted group-open/plan:rotate-90"
            />
          </summary>
          {planning && (
            <div className="mt-4 grid items-start gap-4 min-[700px]:grid-cols-2">
              {source.goals && (
                <SavingsGoals source={source.goals} onChange={planChanged} />
              )}
              {source.monthlyPlan && (
                <MonthlyPlanTile
                  source={source.monthlyPlan}
                  accounts={accounts}
                  version={paydays + planned}
                />
              )}
            </div>
          )}
        </details>
      )}
    </section>
  );
}
