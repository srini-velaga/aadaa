"use client";

import type { components } from "@finance/api-client";
import { use, useEffect, useRef, useState, useTransition } from "react";
import { Section, useAnswer, useLatestAnswer, useRequest } from "../report";
import type { AnswerTransfer } from "../transactions/transactions.types";
import type { Quarter } from "../card-rewards/model";
import { useAlerts } from "./alerts";
import type { AlertList } from "./alert-model";
import {
  AccountGroups,
  AccountLinks,
  type DetailSource,
} from "./account-groups";
import { Balances } from "./balances";
import { CashFlow } from "./cash-flow";
import type { Forecast, OpenPayment } from "./payments";
import type { LoadMonth } from "./expected-detail";
import { LookingAhead } from "./looking-ahead";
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
  loadVendors: (
    period: string,
    category: string,
  ) => Promise<components["schemas"]["Vendors"] | null>;
  loadOverview: (
    range?: OverviewRange,
  ) => Promise<components["schemas"]["Overview"] | null>;
  loadCashFlow: (
    range?: CashFlowRange,
  ) => Promise<components["schemas"]["CashFlow"] | null>;
  loadAccounts: () => Promise<components["schemas"]["DemoAccount"][] | null>;
  openPayment?: OpenPayment;
  loadAhead: () => Promise<Forecast | null>;
  /** The purchases behind one month of the estimate. */
  loadAheadMonth: LoadMonth;
  /** Left out in the demo, where nothing can be saved. */
  answerTransfer?: AnswerTransfer;
  /** Left out in the demo, where the address says which transactions to show. */
  openTransactions?: OpenTransactions;
}

/** The first answer to each request, which the page asks for before it shows. */
export interface OverviewRequests {
  alerts: ReturnType<OverviewSource["loadAlerts"]>;
  balances: ReturnType<OverviewSource["loadOverview"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  ahead: ReturnType<OverviewSource["loadAhead"]>;
}

const tiles =
  "overview-tiles grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,10fr)_minmax(0,7fr)]";

export function PendingReports() {
  return (
    <>
      <PeriodChoice period={YEAR} />
      <NetWorth announce={false} />
      <LoadingTile name="Accounts" announce={false} />
      <div className={tiles}>
        <LoadingTile name="Alerts" announce={false} />
        <LoadingTile name="Spending" announce={false} />
        <LoadingTile name="Cash flow" ink announce={false} />
        <LoadingTile name="Looking ahead" announce={false} />
      </div>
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
          ? `Net worth, spending and cash flow are for the ${period.words}.`
          : "",
    overview,
    cashFlow,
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
  ahead,
  alerts,
  signedIn = false,
}: OverviewRequests & { source: OverviewSource; signedIn?: boolean }) {
  const { period, choose, changing, message, overview, cashFlow } = usePeriod(
    source,
    balances,
    flow,
  );
  const list = useRequest(accounts, source.loadAccounts);
  const stack = useAlerts(source, alerts, list.request);
  const forecast = useRequest(ahead, source.loadAhead);
  const names = useAnswer(list.request) ?? null;
  const answers = useTransferAnswers(source.answerTransfer, (saved) => {
    cashFlow.refresh(saved);
    forecast.refresh(saved);
    void stack.refresh();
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
      <div className={tiles}>
        {stack.tile}
        <Section
          {...cashFlow}
          name="Spending"
          announceFailure={false}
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
          {...cashFlow}
          name="Cash flow"
          fallback={<LoadingTile name="Cash flow" ink />}
          failureWrapper={FailedTile}
        >
          {(report) => (
            <CashFlow
              expand={stack.expand}
              report={report}
              accounts={names}
              onOpen={source.openTransactions}
            />
          )}
        </Section>
        <Section
          {...forecast}
          name="Looking ahead"
          fallback={<LoadingTile name="Looking ahead" />}
          failureWrapper={FailedTile}
        >
          {(data) =>
            !data.ahead.expected &&
            !data.recurring.payments.length &&
            use(list.request)?.every((a) => a.archived_at != null) ? null : (
              <LookingAhead
                {...data}
                open={source.openPayment}
                show={stack.show}
                loadMonth={source.loadAheadMonth}
              />
            )
          }
        </Section>
      </div>
      {stack.dialog}
    </>
  );
}
