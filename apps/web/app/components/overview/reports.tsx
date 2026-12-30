"use client";

import type { components } from "@finance/api-client";
import { use, useEffect, useRef, useState, useTransition } from "react";
import {
  Retry,
  Section,
  useAnswer,
  useLatestAnswer,
  useRequest,
} from "../report";
import type { Quarter } from "../card-rewards/model";
import { Alerts } from "./alerts";
import type { AlertList } from "./alert-model";
import {
  AccountGroups,
  AccountLinks,
  type DetailSource,
} from "./account-groups";
import { Balances } from "./balances";
import type { PaydaySource } from "../paydays/draft";
import type { CashAheadSource } from "../cash-ahead/model";
import type { GoalSource } from "../goals/model";
import type { MonthlyPlanSource } from "../monthly-plan/model";
import type { Forecast, OpenPayment } from "./payments";
import type { LoadMonth } from "./expected-detail";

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

import { FailedTile, LoadingTile } from "./tile";
import type { WatchSource } from "../watching/model";

/** Null means that something could not be loaded. */
export interface OverviewSource extends DetailSource {
  sessionId?: string | null;
  loadAlerts: () => Promise<AlertList | null>;
  readAlert?: (id: string) => Promise<AlertList | null>;
  bringAlertsBack?: () => Promise<AlertList | null>;
  openQuarter?: (value: Quarter) => void;
  openBank?: (id: string) => void;
  loadBreakdown: (
    interval: components["schemas"]["Interval"],
  ) => Promise<components["schemas"]["Breakdown"] | null>;
  /** This month beside the usual pace. */
  loadPace: () => Promise<components["schemas"]["Pace"] | null>;
  /** The review of each finished month. */
  loadRecaps: () => Promise<components["schemas"]["Recaps"] | null>;
  loadVendors: (
    period: string,
    category: string,
  ) => Promise<components["schemas"]["Vendors"] | null>;
  /** Who most of one period's spending went to. */
  loadMerchants: (
    period: string,
  ) => Promise<components["schemas"]["Merchants"] | null>;
  loadOverview: (
    range?: OverviewRange,
  ) => Promise<components["schemas"]["Overview"] | null>;
  loadCashFlow: (
    range?: CashFlowRange,
  ) => Promise<components["schemas"]["CashFlow"] | null>;
  loadAccounts: () => Promise<components["schemas"]["DemoAccount"][] | null>;
  openPayment?: OpenPayment;
  /** Without it, no payday can be set, as in the demo. */
  paydays?: PaydaySource;
  /** Without it, nothing can be planned, as in the demo. */
  cashAhead?: CashAheadSource;
  /** The same for savings goals. */
  goals?: GoalSource;
  /** The same for the monthly plan. */
  monthlyPlan?: MonthlyPlanSource;
  loadAhead: () => Promise<Forecast | null>;
  /** The purchases behind one month of the estimate. */
  loadAheadMonth: LoadMonth;
  /** Left out in the demo, where nothing can be saved. */
  watches?: WatchSource;
  /** Left out in the demo, where the address says which transactions to show. */
  openTransactions?: OpenTransactions;
}

/** The first answer to each request, which the page asks for before it shows. */
export interface OverviewRequests {
  alerts: ReturnType<OverviewSource["loadAlerts"]>;
  balances: ReturnType<OverviewSource["loadOverview"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  review?: {
    initial: Promise<number | null>;
    load: () => Promise<number | null>;
  };
}

export function PendingReports() {
  return (
    <>
      <PeriodChoice period={YEAR} />
      <NetWorth announce={false} />
      <p className="min-h-11 text-sm text-muted">Loading alerts…</p>
      <LoadingTile name="Accounts" announce={false} />
    </>
  );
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
  const [answered, setAnswered] = useState(false);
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
  async function loadOverview(of: Period) {
    const [day, month] = await Promise.all([
      latestDay(),
      // Net worth can do without cash flow.
      latestMonth().catch(() => undefined),
    ]);
    return day ? source.loadOverview(overviewRange(of, day, month)) : null;
  }
  const overview = useRequest(balances, () => loadOverview(period));
  // Newer data can arrive while the page is open. An answer that ends later than expected
  // is longer than its period, so the right one is asked for.
  async function loadCashFlow(of: Period) {
    const month = await latestMonth();
    if (!month) return null;
    const report = await source.loadCashFlow({ start: firstMonth(of, month) });
    const newer = report?.months.at(-1)?.period;
    if (!newer || newer === month) return report;
    latest.current.month = newer;
    // Its balances can have moved on too.
    overview.refresh(false);
    return source.loadCashFlow({ start: firstMonth(of, newer) });
  }
  const cashFlow = useRequest(flow, () => loadCashFlow(period));

  const { answer: worth, ...worthIs } = useLatestAnswer(overview.request);
  const { answer: flows, ...flowsAre } = useLatestAnswer(cashFlow.request);
  const settled = !changing && worthIs.current && flowsAre.current;
  // Each answers for its own latest data, which can be from different months. That shows
  // only once both are here, and again when newer data arrives while the page is open.
  const month = flows?.months.at(-1)?.period;
  const wanted =
    worth &&
    month &&
    worth.coverage.total > 0 &&
    flows.coverage.total > 0 &&
    flows.months[0].period === firstMonth(period, month)
      ? overviewRange(period, worth.day, month)
      : null;
  const apart = !!wanted && !wanted.start.startsWith(worth!.history[0].period);
  const { change } = overview;
  const asked = useRef<string>(undefined);
  useEffect(() => {
    if (!worth || !wanted || !apart || !settled) return;
    const once = [wanted.start, wanted.interval, worth.day].join();
    if (asked.current === once) return;
    asked.current = once;
    latest.current = { month, day: worth.day };
    startChange(() =>
      change(async () => {
        const next = await source.loadOverview(wanted).catch(() => null);
        // Nobody asked for this at first, so a failure leaves what is there.
        return next ?? (chosen ? null : worth);
      }),
    );
  });

  // Once a choice is answered, a refresh of it stays quiet: the old figures still hold.
  if (settled && !answered) setAnswered(true);
  const loading = changing || !answered;
  return {
    period,
    changing: chosen && changing,
    message: !chosen
      ? ""
      : loading
        ? `Loading the ${period.words}…`
        : worth && flows && !apart
          ? `Net worth is for the ${period.words}.`
          : "",
    overview,
    choose(next: Period) {
      setPeriod(next);
      setChosen(true);
      setAnswered(false);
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
  review,
  alerts,
  signedIn = false,
}: OverviewRequests & { source: OverviewSource; signedIn?: boolean }) {
  const { period, choose, changing, message, overview } = usePeriod(
    source,
    balances,
    flow,
  );
  const list = useRequest(accounts, source.loadAccounts);
  // Always count the same queue as Transactions, independent of the chosen range.
  const questions = useRequest<number | components["schemas"]["CashFlow"]>(
    review?.initial ?? flow,
    review?.load ?? source.loadCashFlow,
  );
  const queue = useAnswer(questions.request);
  const count =
    typeof queue === "number" ? queue : queue?.transfers_to_review.length;
  const names = useAnswer(list.request) ?? null;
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
      <Alerts
        source={source}
        initial={alerts}
        count={count}
        accounts={list.request}
      />
      {queue === undefined && (
        <p role="status" className="sr-only">
          Loading questions…
        </p>
      )}
      {queue === null && (
        <Retry name="Questions to review" retry={questions.retry} />
      )}
      <Section
        {...list}
        name="Accounts"
        fallback={<LoadingTile name="Accounts" />}
        failureWrapper={FailedTile}
      >
        {(items) =>
          items.length > 0 && (
            <div className="grid min-h-64 grid-cols-1 content-start gap-4">
              <AccountGroups
                accounts={items}
                report={use(overview.request)}
                source={source}
              />
              <AccountLinks signedIn={signedIn} />
            </div>
          )
        }
      </Section>
    </>
  );
}
