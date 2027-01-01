"use client";

import type { components } from "@finance/api-client";
import {
  Suspense,
  use,
  useEffect,
  useRef,
  useState,
  useTransition,
  type ReactNode,
} from "react";
import {
  Retry,
  Section,
  useAnswer,
  useLatestAnswer,
  useRequest,
} from "../report";
import { Alerts } from "./alerts";
import type { AlertList } from "./alert-model";
import { DemoAccountsSheet } from "../accounts/demo-accounts-sheet";
import { AccountsSheetState, useAccountsSheet } from "../accounts/sheet-state";
import type { TransactionRecord } from "../transactions/transactions.types";
import { AccountsTile } from "./accounts-tile";
import { Balances } from "./balances";
import {
  fitHistory,
  isTall,
  periodsFor,
  withoutTheEmptyStart,
  type FittedOverview,
} from "./history-range";
import { activityScope, MonthSoFar } from "./month-so-far";
import { RecentActivity } from "./recent-activity";
import type { PaydaySource } from "../paydays/draft";
import type { CashAheadSource } from "../cash-ahead/model";
import type { GoalSource } from "../goals/model";
import type { MonthlyPlanSource } from "../monthly-plan/model";
import type { Ahead, OpenPayment, Recurring } from "./payments";
import type { LoadMonth } from "./expected-detail";

import { arrivalNews, arrivingOf, FirstVisit, isArriving } from "./first-visit";
import { FailedNetWorth, NetWorth } from "./net-worth";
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

type Schema = components["schemas"];

/** Null means that something could not be loaded. */
export interface OverviewSource {
  sessionId?: string | null;
  /** The latest transactions, newest first. */
  loadRecent: () => Promise<readonly TransactionRecord[] | null>;
  /** Before a link to one account on Investments. Left out in the demo. */
  openInvestment?: (id: string) => void;
  loadAlerts: () => Promise<AlertList | null>;
  readAlert?: (id: string) => Promise<AlertList | null>;
  bringAlertsBack?: () => Promise<AlertList | null>;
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
  loadAhead: () => Promise<Ahead | null>;
  loadRecurring: () => Promise<Recurring | null>;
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
  balances: Promise<FittedOverview | null>;
  recent: ReturnType<OverviewSource["loadRecent"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  /** Whether what was kept can be said. Only the demo, which never changes, knows it. */
  kept?: Promise<boolean>;
  review?: {
    initial: Promise<number | null>;
    load: () => Promise<number | null>;
  };
}

const columns = "grid grid-cols-1 items-start gap-4 lg:grid-cols-[1.08fr_1fr]";

export function PendingReports() {
  return <NetWorth announce={false} />;
}

/**
 * What is below the summary waits for its first answer, because nobody knows before that
 * how tall it gets. A failure is an answer too.
 */
function AfterSummary({
  first,
  children,
}: {
  first: OverviewRequests["balances"];
  children: ReactNode;
}) {
  use(first);
  return children;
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
  /** The answers from before the page showed, until something has changed since. */
  const first = useRef<{ balances: typeof balances; flow: typeof flow } | null>(
    {
      balances,
      flow,
    },
  );

  // Without a range the API answers for its latest data. The first answers did the same,
  // and one that failed is asked for again.
  async function latestMonth() {
    latest.current.month ??= (
      (await first.current?.flow) ?? (await source.loadCashFlow())
    )?.months.at(-1)?.period;
    return latest.current.month;
  }
  async function latestDay() {
    latest.current.day ??= (
      (await first.current?.balances) ?? (await source.loadOverview())
    )?.day;
    return latest.current.day;
  }
  async function loadOverview(of: Period) {
    const [day, month] = await Promise.all([
      latestDay(),
      // Net worth can do without cash flow.
      latestMonth().catch(() => undefined),
    ]);
    return day
      ? fitHistory(
          source.loadOverview(overviewRange(of, day, month)),
          source.loadOverview,
        )
      : null;
  }
  const overview = useRequest<FittedOverview>(balances, () =>
    loadOverview(period),
  );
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
        const next = await fitHistory(
          source.loadOverview(wanted),
          source.loadOverview,
        ).catch(() => null);
        // Nobody asked for this at first, so a failure leaves what is there.
        return next ?? (chosen ? null : worth);
      }),
    );
  });

  // What there is to choose from only a year can tell, and it stays for the others.
  const [year, setYear] = useState<FittedOverview | null>();
  if (
    period === YEAR &&
    !changing &&
    worthIs.current &&
    worth !== year &&
    worth
  )
    setYear(worth);
  // Which accounts have any activity does not depend on the choice either.
  const [covered, setCovered] = useState<Schema["CashFlow"]>();
  if (period === YEAR && !changing && flowsAre.current && flows !== covered)
    if (flows) setCovered(flows);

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
    cashFlow,
    year,
    covered: covered ?? flows ?? null,
    periods: periodsFor(year, month),
    /** After something was added, archived or read from a bank. */
    refresh(changed: boolean) {
      first.current = null;
      latest.current = {};
      asked.current = undefined;
      overview.refresh(changed);
      cashFlow.refresh(changed);
    },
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

/** What the owner has put away counts nowhere on the page. */
const active = (accounts?: Awaited<OverviewRequests["accounts"]>) =>
  accounts?.filter(({ archived_at }) => archived_at === null) ?? null;

/** The sections beside the accounts. Each loads and fails by itself. */
function Activity({
  source,
  kept,
  cashFlow,
  covered,
  recent,
  accounts,
  signedIn,
  arriving,
}: {
  source: OverviewSource;
  signedIn: boolean;
  /** Whether a bank still sends its first balances, and transactions after them. */
  arriving: boolean;
  kept: OverviewRequests["kept"];
  cashFlow: ReturnType<typeof useRequest<Schema["CashFlow"]>>;
  /** What tells the accounts that have activity. */
  covered: Pick<Schema["CashFlow"], "coverage"> | null;
  recent: ReturnType<typeof useRequest<readonly TransactionRecord[]>>;
  accounts: Awaited<OverviewRequests["accounts"]>;
}) {
  const names = active(accounts);
  const seen = useAnswer(recent.request)?.map(({ accountId }) => accountId);
  // A transaction can be on screen without counting in the month, such as a pending one
  // or one in another currency.
  const counted = covered && activityScope(covered, names);
  const listed = covered && activityScope(covered, names, seen);
  return (
    <div className="grid grid-cols-1 gap-4">
      <Section
        {...cashFlow}
        name="This month"
        fallback={<LoadingTile name="This month" />}
        failureWrapper={FailedTile}
      >
        {(report) => (
          <MonthSoFar
            report={report}
            scope={counted}
            checks={source}
            kept={kept}
          />
        )}
      </Section>
      <Section
        {...recent}
        name="Recent activity"
        fallback={<LoadingTile name="Recent activity" />}
        failureWrapper={FailedTile}
      >
        {(items) =>
          items.length === 0 && (arriving || names?.length === 0) ? null : (
            <RecentActivity
              items={items}
              accounts={accounts}
              scope={listed}
              canImport={signedIn}
            />
          )
        }
      </Section>
    </div>
  );
}

function Page({
  source,
  balances,
  flow,
  accounts,
  kept,
  recent: firstRecent,
  review,
  alerts,
  signedIn = false,
  accountsSheet,
}: ReportsProps) {
  const {
    period,
    choose,
    changing,
    message,
    overview,
    cashFlow,
    year,
    covered,
    periods,
    refresh,
  } = usePeriod(source, balances, flow);
  const list = useRequest(accounts, source.loadAccounts);
  const notices = useRequest(alerts, source.loadAlerts);
  const recent = useRequest(firstRecent, source.loadRecent);
  // Always count the same queue as Transactions, independent of the chosen range.
  const questions = useRequest<number | Schema["CashFlow"]>(
    review?.initial ?? flow,
    review?.load ?? source.loadCashFlow,
  );
  const queue = useAnswer(questions.request);
  const count =
    typeof queue === "number" ? queue : queue?.transfers_to_review.length;
  const all = useAnswer(list.request);
  const names = active(all);
  const sheet = useAccountsSheet()!;
  // The demo has no banks to wait for.
  const arriving = arrivingOf(
    signedIn ? (all ?? null) : null,
    sheet.banks?.list,
  );
  const { wake } = sheet;
  // The sheet follows the banks until everything is here. Then Overview reads it too.
  const starting =
    signedIn &&
    !!all &&
    (all.length === 0 || all.some((one) => isArriving(one, undefined)));
  useEffect(() => {
    if (starting) wake();
  }, [starting, wake]);
  const latest = useAnswer(recent.request);
  const known = useAnswer(overview.request);
  const [waited, setWaited] = useState(false);
  if (arriving.size > 0 && !waited) setWaited(true);
  const whole =
    !!year && withoutTheEmptyStart(year.history).length < year.history.length;
  return (
    <>
      <Section
        {...overview}
        name="Net worth"
        fallback={<NetWorth />}
        failureWrapper={FailedNetWorth}
      >
        {(report) => {
          const balances = (
            <Balances
              report={report}
              accounts={all ?? null}
              // An empty list with banks that are not known is no first visit.
              archived={all && (all.length > 0 || (signedIn ? null : false))}
              signedIn={signedIn}
              tall={isTall(year)}
              only={names?.length === 1 && signedIn ? names[0] : undefined}
              arriving={arriving}
            />
          );
          return signedIn ? (
            <FirstVisit
              owner={source.sessionId}
              report={report}
              accounts={all}
              banks={sheet.banks}
              arriving={arriving}
              flow={covered}
              latest={latest}
            >
              {balances}
            </FirstVisit>
          ) : (
            balances
          );
        }}
      </Section>
      {signedIn && (
        <p role="status" className="sr-only">
          {waited && known ? arrivalNews(known.coverage, arriving.size) : ""}
        </p>
      )}
      {periods.length > 0 && (
        <PeriodChoice
          period={period}
          periods={periods}
          whole={whole}
          changing={changing}
          message={message}
          onChoose={choose}
        />
      )}
      <Suspense>
        <AfterSummary first={balances}>
          <Alerts
            source={source}
            request={notices}
            count={count}
            accounts={list.request}
          >
            {queue === undefined && (
              <p role="status" className="sr-only">
                Loading questions…
              </p>
            )}
            {queue === null && review && (
              <Retry name="Questions to review" retry={questions.retry} />
            )}
            {all?.length !== 0 && (
              <div
                className={
                  names?.length === 0 ||
                  (latest?.length === 0 && arriving.size > 0)
                    ? ""
                    : columns
                }
              >
                {names?.length !== 0 && (
                  <Section
                    {...list}
                    name="Accounts"
                    fallback={<LoadingTile name="Accounts" />}
                    failureWrapper={FailedTile}
                  >
                    {(items) => (
                      <Suspense
                        fallback={
                          <AccountsTile
                            accounts={items}
                            report={null}
                            links={source}
                            signedIn={signedIn}
                            arriving={arriving}
                          />
                        }
                      >
                        <KnownAccounts
                          accounts={items}
                          request={overview.request}
                          links={source}
                          signedIn={signedIn}
                          arriving={arriving}
                        />
                      </Suspense>
                    )}
                  </Section>
                )}
                <Activity
                  source={source}
                  kept={kept}
                  cashFlow={
                    review
                      ? cashFlow
                      : {
                          ...cashFlow,
                          // The questions come from the same report there.
                          retry() {
                            cashFlow.retry();
                            questions.retry();
                          },
                        }
                  }
                  covered={covered}
                  recent={recent}
                  accounts={all ?? null}
                  signedIn={signedIn}
                  arriving={arriving.size > 0}
                />
              </div>
            )}
          </Alerts>
        </AfterSummary>
      </Suspense>
      {accountsSheet ? (
        accountsSheet((what) => {
          notices.refresh(false);
          if (what === "banks") return;
          const changed = what === "figures";
          refresh(changed);
          list.refresh(changed);
          recent.refresh(changed);
          questions.refresh(false);
        }, all ?? null)
      ) : (
        <DemoAccountsSheet accounts={list} report={overview.request} />
      )}
    </>
  );
}

/** The accounts don't wait for the total. */
function KnownAccounts({
  request,
  ...tile
}: Omit<Parameters<typeof AccountsTile>[0], "report"> & {
  request: OverviewRequests["balances"];
}) {
  return <AccountsTile {...tile} report={use(request)} />;
}

/**
 * What changed in the sheet. Newer balances alone may still fail to load, and then the
 * ones on screen stay. The banks alone only decide what needs a sign-in.
 */
export type OnChanged = (what: "figures" | "balances" | "banks") => void;

type ReportsProps = OverviewRequests & {
  source: OverviewSource;
  signedIn?: boolean;
  /** Where people sign in, given what to do after they changed something in it. */
  accountsSheet?: (
    onChanged: OnChanged,
    accounts: Awaited<OverviewRequests["accounts"]>,
  ) => ReactNode;
};

export function Reports(props: ReportsProps) {
  return (
    <AccountsSheetState>
      <Page {...props} />
    </AccountsSheetState>
  );
}
