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
  firstMonth,
  overviewRange,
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
 * Net worth and cash flow for one period. Each ends with its latest data, so the page has
 * to know the latest month with transactions and the latest day with a balance.
 */
function usePeriod(
  source: OverviewSource,
  balances: OverviewRequests["balances"],
  flow: OverviewRequests["flow"],
) {
  const [period, setPeriod] = useState(YEAR);
  const [chosen, setChosen] = useState(false);
  const [changing, startChange] = useTransition();
  const latest = useRef<{ month?: string; day?: string }>({});

  // Without a range the API answers for its latest data. The first answers did the same,
  // and one that failed is asked for again.
  async function latestMonth() {
    latest.current.month ??= (
      (await flow) ?? (await source.loadCashFlow())
    )?.months.at(-1)?.period;
    return latest.current.month;
  }
  async function latestDay() {
    latest.current.day ??= ((await balances) ?? (await source.loadOverview()))
      ?.day;
    return latest.current.day;
  }
  // Newer data can arrive while the page is open. An answer that ends later than expected
  // is longer than its period, so the right one is asked for.
  async function loadCashFlow(of: Period) {
    const month = await latestMonth();
    if (!month) return null;
    const report = await source.loadCashFlow({ start: firstMonth(of, month) });
    const newer = report?.months.at(-1)?.period;
    if (!newer || newer === month) return report;
    latest.current.month = newer;
    return source.loadCashFlow({ start: firstMonth(of, newer) });
  }
  async function loadOverview(of: Period) {
    const [day, month] = await Promise.all([
      latestDay(),
      // Net worth can do without cash flow.
      latestMonth().catch(() => undefined),
    ]);
    if (!day) return null;
    const range = overviewRange(of, day, month);
    const report = await source.loadOverview(range);
    if (!report) return null;
    latest.current.day = report.day;
    const newer = overviewRange(of, report.day, latest.current.month);
    return newer.start === range.start ? report : source.loadOverview(newer);
  }
  const overview = useRequest(balances, () => loadOverview(period));
  const cashFlow = useRequest(flow, () => loadCashFlow(period));

  const worth = useAnswer(overview.request);
  const flows = useAnswer(cashFlow.request);
  const { change } = overview;
  const aligned = useRef(false);
  useEffect(() => {
    if (aligned.current || chosen || !worth || !flows) return;
    aligned.current = true;
    // The first answers can go back a year from different months.
    const range = overviewRange(YEAR, worth.day, flows.months.at(-1)?.period);
    if (
      worth.coverage.total > 0 &&
      flows.coverage.total > 0 &&
      !range.start.startsWith(worth.history[0].period)
    )
      startChange(() =>
        // Nobody asked for this one, so a failure leaves what is there.
        change(async () => (await source.loadOverview(range)) ?? worth),
      );
  }, [chosen, worth, flows, change, source]);

  const loading = changing || worth === undefined || flows === undefined;
  return {
    period,
    changing: chosen && changing,
    message: !chosen
      ? ""
      : loading
        ? `Loading the ${period.words}…`
        : worth && flows
          ? `Net worth, spending and cash flow are for the ${period.words}.`
          : "",
    overview,
    cashFlow: {
      ...cashFlow,
      retry() {
        // Net worth had to choose its months without cash flow.
        const alone = latest.current.month === undefined;
        cashFlow.retry();
        if (alone) overview.refresh(false);
      },
    },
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
        hidden={names?.length === 0}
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
