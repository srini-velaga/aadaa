"use client";

import type { components } from "@finance/api-client";
import { use, useEffect, useRef, useState, useTransition } from "react";
import { Section, useAnswer, useRequest } from "../report";
import type {
  AnswerTransfer,
  TransactionPage,
} from "../transactions/transactions.types";
import { Accounts, Totals, type Account } from "./accounts";
import { Balances } from "./balances";
import { CashFlow } from "./cash-flow";
import type { AccountNames } from "./coverage";
import { Latest } from "./latest";
import { NetWorth, NetWorthFrame } from "./net-worth";
import {
  drawsDays,
  firstMonth,
  thisMonth,
  YEAR,
  type CashFlowRange,
  type OpenTransactions,
  type OverviewRange,
  type Period,
} from "./period";
import { PeriodChoice } from "./period-choice";
import { Spending } from "./spending";
import { FailedTile, LoadingTile } from "./tile";
import { useTransferAnswers } from "./transfers";

/** Null means that something could not be loaded. */
export interface OverviewSource {
  loadOverview: (
    range?: OverviewRange,
  ) => Promise<components["schemas"]["Overview"] | null>;
  loadCashFlow: (
    range?: CashFlowRange,
  ) => Promise<components["schemas"]["CashFlow"] | null>;
  loadAccounts: () => Promise<Account[] | null>;
  loadLatest: () => Promise<TransactionPage | null>;
  /** Left out in the demo, where nothing can be saved. */
  answerTransfer?: AnswerTransfer;
  /** Left out in the demo, where the address says which transactions to show. */
  openTransactions?: OpenTransactions;
}

/** The first answer to each request, which the page asks for before it shows. */
export interface OverviewRequests {
  balances: ReturnType<OverviewSource["loadOverview"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  latest: ReturnType<OverviewSource["loadLatest"]>;
}

const tiles =
  "grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,8fr)_minmax(0,5fr)]";

export function PendingReports() {
  return (
    <>
      <PeriodChoice period={YEAR} />
      <NetWorth announce={false} />
      <div className={tiles}>
        <LoadingTile name="Spending" announce={false} />
        <LoadingTile name="Accounts" announce={false} />
        <LoadingTile name="Latest" announce={false} />
        <LoadingTile name="Cash flow" ink announce={false} />
      </div>
    </>
  );
}

/**
 * Someone without an account sees only the first step. Only an empty page waits for the
 * accounts, and only the first time, so that trying them again leaves it alone.
 */
function LatestOrNothing({
  page,
  accounts,
  names,
}: {
  page: TransactionPage;
  accounts: OverviewRequests["accounts"];
  names: AccountNames;
}) {
  if (page.items.length === 0 && (names ?? use(accounts))?.length === 0)
    return null;
  return <Latest page={page} />;
}

/**
 * Net worth and cash flow for one period. Cash flow decides where it ends, with the
 * latest month that has transactions. Net worth goes on to the latest balance.
 */
function usePeriod(
  source: OverviewSource,
  balances: OverviewRequests["balances"],
  flow: OverviewRequests["flow"],
) {
  const [period, setPeriod] = useState(YEAR);
  const [chosen, setChosen] = useState(false);
  const [changing, startChange] = useTransition();
  /** The latest month with transactions and day with a balance, once they are known. */
  const latest = useRef<{ month?: string; day?: string }>({});

  async function startOf(period: Period) {
    const { months } = (latest.current.month ? null : await flow) ?? {};
    const month = latest.current.month ?? months?.at(-1)?.period;
    if (month) return firstMonth(period, month);
    // Without cash flow, its own range is the best answer for a year.
    if (period === YEAR) return undefined;
    const day = latest.current.day ?? (await balances)?.day;
    return firstMonth(period, day?.slice(0, 7) ?? thisMonth());
  }
  const loadCashFlow = async (of: Period) => {
    const start = await startOf(of);
    return source.loadCashFlow(start ? { start } : undefined);
  };
  const loadOverview = async (of: Period) => {
    const start = await startOf(of);
    if (!start) return source.loadOverview();
    const day = latest.current.day ?? (await balances)?.day;
    return source.loadOverview({
      start: start + "-01",
      ...(drawsDays(of, start, day) && { interval: "day" }),
    });
  };
  const overview = useRequest(balances, () => loadOverview(period));
  const cashFlow = useRequest(flow, () => loadCashFlow(period));

  const worth = useAnswer(overview.request);
  const flows = useAnswer(cashFlow.request);
  const { change } = overview;
  const aligned = useRef(false);
  useEffect(() => {
    if (worth) latest.current.day = worth.day;
    if (flows) latest.current.month = flows.months.at(-1)?.period;
    if (aligned.current || !worth || !flows) return;
    aligned.current = true;
    // Both first answers go back a year from their own latest day.
    const start = flows.months[0].period;
    if (
      !chosen &&
      worth.coverage.total > 0 &&
      flows.coverage.total > 0 &&
      worth.history[0].period !== start
    )
      startChange(() =>
        change(() => source.loadOverview({ start: start + "-01" })),
      );
  });

  return {
    period,
    changing: chosen && changing,
    message: !chosen
      ? ""
      : changing
        ? `Loading the ${period.words}…`
        : `Net worth, spending and cash flow are for the ${period.words}.`,
    overview,
    cashFlow,
    choose(next: Period) {
      setPeriod(next);
      setChosen(true);
      startChange(() => {
        overview.change(() => loadOverview(next));
        cashFlow.change(() => loadCashFlow(next));
      });
    },
  };
}

export function Reports({
  source,
  balances,
  flow,
  accounts,
  latest,
  signedIn = false,
}: OverviewRequests & { source: OverviewSource; signedIn?: boolean }) {
  const { period, choose, changing, message, overview, cashFlow } = usePeriod(
    source,
    balances,
    flow,
  );
  const list = useRequest(accounts, source.loadAccounts);
  const newest = useRequest(latest, source.loadLatest);
  const names = useAnswer(list.request) ?? null;
  // The latest transactions say which of them do not count.
  const answers = useTransferAnswers(source.answerTransfer, (saved) => {
    cashFlow.refresh(saved);
    newest.refresh(saved);
  });
  return (
    <>
      <PeriodChoice
        period={period}
        changing={changing}
        message={message}
        onChoose={choose}
      />
      <Section
        {...overview}
        name="Net worth"
        fallback={<NetWorth />}
        failureWrapper={NetWorthFrame}
      >
        {(report) => (
          <Balances report={report} accounts={names} signedIn={signedIn} />
        )}
      </Section>
      <div className={tiles}>
        <Section
          {...cashFlow}
          name="Spending"
          fallback={<LoadingTile name="Spending" />}
          failureWrapper={FailedTile}
        >
          {(report) => (
            <Spending
              report={report}
              accounts={names}
              onOpen={source.openTransactions}
              answers={answers}
            />
          )}
        </Section>
        <Section
          {...list}
          name="Accounts"
          fallback={<LoadingTile name="Accounts" />}
          failureWrapper={FailedTile}
        >
          {(items) => (
            <Accounts accounts={items}>
              <Section
                {...overview}
                name="Assets and debts"
                fallback={<p className="text-sm">Loading assets and debts…</p>}
              >
                {(report) => <Totals report={report} accounts={items} />}
              </Section>
            </Accounts>
          )}
        </Section>
        <Section
          {...newest}
          name="Latest"
          fallback={<LoadingTile name="Latest" />}
          failureWrapper={FailedTile}
        >
          {(page) => (
            <LatestOrNothing page={page} accounts={accounts} names={names} />
          )}
        </Section>
        <Section
          {...cashFlow}
          name="Cash flow"
          fallback={<LoadingTile name="Cash flow" ink />}
          failureWrapper={FailedTile}
        >
          {(report) => (
            <CashFlow
              report={report}
              accounts={names}
              onOpen={source.openTransactions}
            />
          )}
        </Section>
      </div>
    </>
  );
}
