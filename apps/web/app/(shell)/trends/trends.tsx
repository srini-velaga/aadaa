"use client";

import { PeriodTotals } from "./period-totals";
import { usePathname } from "next/navigation";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useCashFlow, View } from "../../components/cash-flow-view";
import type { Period, Target } from "../../components/cash-flow-view/model";
import {
  arrivingAccount,
  arrivingAlert,
  clearAccount,
  clearAlert,
  returningSelection,
} from "../../components/cash-flow-view/return";
import {
  useAnswers,
  useReturns,
} from "../../components/cash-flow-view/requests";
import { knownAlerts } from "../../components/overview/alert-model";
import { SpendingNotes } from "../../components/overview/spending";
import {
  Coverage,
  PossibleCopies,
  type AccountNames,
} from "../../components/overview/coverage";
import { LookingAhead } from "../../components/overview/looking-ahead";
import { addMonths } from "../../components/overview/period";
import type {
  OverviewSource,
  OverviewRequests,
} from "../../components/overview/reports";
import { SavingsGoals } from "../../components/goals/goals";
import { MonthlyPlanTile } from "../../components/monthly-plan/monthly-plan";
import { CashAheadTile } from "../../components/cash-ahead/cash-ahead";
import { ExpectedIncome } from "../../components/paydays/expected-income";
import { FailedTile, LoadingTile } from "../../components/overview/tile";
import { Retry, Section, useAnswer, useRequest } from "../../components/report";
import { PageTitle } from "../../components/shell";
import { has } from "../../components/watching/model";
import { useWatches } from "../../components/watching/use-watches";
import { WatchForm, type Asked } from "../../components/watching/watch-form";
import { Watching } from "../../components/watching/watching";
import { PaceScene, type Pace } from "../../components/spending/pace";
import { Frame } from "../../components/spending/scene";

const spendingViews = ["This month", "History"] as const;
type SpendingChoice = (typeof spendingViews)[number];

/** Addresses that open Cash flow, and whether on the newest finished month. */
const links: Record<string, boolean> = {
  "#cash-flow": false,
  "#review": true,
  "#recap": true,
};
function onFragment(changed: () => void) {
  addEventListener("hashchange", changed);
  return () => removeEventListener("hashchange", changed);
}

const PAYS = new Set(["checking", "credit_card", "cash"]);
const sections = ["Spending", "Cash flow", "Forecast"] as const;
type Choice = (typeof sections)[number];

function Picker({
  section,
  choose,
}: {
  section: Choice;
  choose?: (section: Choice) => void;
}) {
  return (
    <>
      <PageTitle>Trends</PageTitle>
      <div
        role="group"
        aria-label="Trends"
        className="mb-4 flex flex-wrap gap-1 rounded-[1.75rem] bg-white p-1 sm:w-fit"
      >
        {sections.map((name) => (
          <button
            key={name}
            disabled={!choose}
            aria-pressed={name === section}
            className="min-h-11 grow rounded-full px-4 font-semibold transition-colors hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 aria-pressed:bg-ink aria-pressed:text-white forced-colors:aria-pressed:outline-2"
            onClick={() => choose?.(name)}
          >
            {name}
          </button>
        ))}
      </div>
    </>
  );
}

/** What the scene of Spending shows. */
function SpendingPicker({
  view,
  choose,
}: {
  view: SpendingChoice;
  choose?: (view: SpendingChoice) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Spending view"
      className="mb-2 flex flex-wrap gap-1"
    >
      {spendingViews.map((name) => (
        <button
          key={name}
          disabled={!choose}
          aria-pressed={name === view}
          className="min-h-11 rounded-full px-4 text-muted transition-colors hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 aria-pressed:bg-white aria-pressed:font-semibold aria-pressed:text-ink forced-colors:aria-pressed:outline-2"
          onClick={() => choose?.(name)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

export function PendingTrends() {
  return (
    <>
      <Picker section="Spending" />
      <SpendingPicker view="This month" />
      <PaceScene announce={false} />
      <LoadingTile name="Spending" announce={false} />
    </>
  );
}

export function Trends({
  source,
  flow,
  accounts,
  alerts,
  pace,
  onReturn,
}: Pick<OverviewRequests, "flow" | "accounts" | "alerts"> & {
  pace: ReturnType<OverviewSource["loadPace"]>;
  source: OverviewSource;
  /** Someone came back after a while, so other things can have changed too. */
  onReturn?: () => void;
}) {
  const [alert] = useState(() => arrivingAlert(source));
  // Counts the changes of paydays, which the next 30 days use.
  const [paydays, countPaydays] = useState(0);
  const paydaysChanged = useCallback(() => countPaydays((n) => n + 1), []);
  const [cashAccount, setCashAccount] = useState(() => arrivingAccount(source));
  const arrived = useCallback(() => setCashAccount(undefined), []);
  // The same for all that the monthly plan uses.
  const [planned, countPlanned] = useState(0);
  const planChanged = useCallback(() => countPlanned((n) => n + 1), []);
  useEffect(() => {
    clearAlert();
    clearAccount();
  }, []);
  const [saved] = useState(() => returningSelection(source));
  // The full screen view opens from the totals, the cash flow or the forecast.
  const [expanded, expandTotals] = useState(
    !!saved && !saved.section && saved.from === "Trends",
  );
  const [section, choose] = useState<Choice>(() => {
    if (alert) return "Cash flow";
    if (cashAccount) return "Forecast";
    if (saved && !expanded)
      return (
        saved.section ?? (saved.from === "Cash flow" ? saved.from : "Forecast")
      );
    return "Spending";
  });
  const [target] = useState<Target | undefined>(
    () =>
      alert ??
      (saved?.from === "Cash flow" && saved.opened
        ? { period: saved.opened, compare: false }
        : undefined),
  );
  const path = usePathname();
  // Empty while the page is first drawn, because a server never gets the fragment.
  const fragment = useSyncExternalStore(
    onFragment,
    // The page can be drawn just before the address changes from another one.
    () => (location.pathname === path ? location.hash : ""),
    () => "",
  );
  // An alert has this one and says more, and Back knows what was open.
  const [seen, see] = useState(() =>
    alert ? "#cash-flow" : saved ? location.hash : "",
  );
  // Counted, because the same address can lead here again.
  const [linked, arriveBy] = useState<{ to: string; nth: number }>();
  if (seen !== fragment) {
    see(fragment);
    if (fragment in links) {
      arriveBy((last) => ({ to: fragment, nth: (last?.nth ?? 0) + 1 }));
      choose("Cash flow");
    }
  }
  const named = useRequest(accounts, source.loadAccounts);
  const names = useAnswer(named.request) ?? null;
  const list = useAnswer(alerts);
  const spendingAlerts = list ? knownAlerts(list) : [];
  const history = useRequest(flow, source.loadCashFlow);
  const thisMonth = useRequest(pace, source.loadPace);
  const returns = useReturns(() => {
    named.refresh(false);
    history.refresh(false);
    thisMonth.refresh(false);
    onReturn?.();
  });
  // One part that is read again takes the others along, so that they still agree.
  const [tries, countTries] = useState(0);
  const version = returns + tries;
  const readAgain = () => {
    history.refresh(false);
    countTries((n) => n + 1);
  };
  const watches = useWatches(source.watches, returns);
  const forecast = useAnswers(
    section === "Forecast" ? section : undefined,
    source.loadAhead,
  );
  // Every comparison needs to know what is missing from the months before.
  const recaps = useAnswers("recaps", source.loadRecaps, version);
  const { dialog, show, expand } = useCashFlow(source, {
    alerts: spendingAlerts,
    returnTo: section === "Spending" ? "Trends" : section,
    accounts: names,
    recaps,
    version,
  });
  const paced = useAnswer(thisMonth.request);
  // The history is there for a month that nothing is known about yet, and where the pace
  // could not be loaded. The demo's API can also be too old to have one.
  const usable = paced === undefined || !!paced?.through;
  const [chosen, chooseView] = useState<SpendingChoice | undefined>(() =>
    expanded || (saved?.section === "Spending" && !saved.now)
      ? "History"
      : saved?.now && "This month",
  );
  const view = chosen ?? (usable ? "This month" : "History");
  const now = section !== "Cash flow" && view === "This month";
  // What this month covers is said beside its amount and in full below.
  const month = paced ? monthOf(paced) : undefined;
  const covered = useAnswers(
    now ? month?.period : undefined,
    () => loadCoverage(source, month!, paced!.as_of),
    version,
  );
  // A house or a loan has a balance and nothing to spend.
  const everyMonth = (id: string) => {
    const kind = names?.find((account) => account.id === id)?.kind;
    return !kind || PAYS.has(kind);
  };
  const watchList = watches.report?.watches ?? [];
  const [asked, ask] = useState<Asked>();
  const [said, say] = useState("");
  const watching = useRef<HTMLDivElement>(null);
  const changed = useRef(false);
  useEffect(() => {
    // A row that is gone can't take the focus back when its window closes. Only once,
    // because the next report can be there for another month.
    if (!changed.current) return;
    changed.current = false;
    if (document.activeElement === document.body)
      watching.current?.focus({ preventScroll: true });
  }, [watches.report]);
  const calendar = section === "Spending" || section === "Cash flow";
  return (
    <div className="wrap-anywhere">
      <Picker section={section} choose={choose} />
      <div hidden={!calendar} className="space-y-4">
        {section === "Spending" && (
          <SpendingPicker view={view} choose={chooseView} />
        )}
        <View
          key={linked?.nth}
          target={target}
          latestRecap={!!linked && links[linked.to]}
          recaps={recaps}
          accounts={names}
          show={show}
          version={version}
          section={section === "Cash flow" ? section : "Spending"}
          source={source}
          alerts={spendingAlerts}
          watch={
            // Without the list, nobody can tell what is watched already.
            watches.report && {
              has: (member) => watchList.some((watch) => has(watch, member)),
              open: (member) => ask({ member }),
            }
          }
          now={
            now
              ? {
                  month:
                    paced === undefined ? undefined : (month?.period ?? null),
                  again: readAgain,
                  asOf: paced?.as_of,
                  known: paced?.days.findLast(({ spent }) => spent !== null)
                    ?.spent,
                  scene: (period) => (
                    <Section
                      {...thisMonth}
                      retry={() => {
                        thisMonth.retry();
                        readAgain();
                      }}
                      name="Spending this month"
                      fallback={<PaceScene />}
                      failureWrapper={Frame}
                    >
                      {(report) => (
                        <PaceScene
                          // A picked day belongs to its month.
                          key={report.month}
                          pace={report}
                          period={period}
                          silent={covered.answer?.warnings
                            .find(({ code }) => code === "missing_transactions")
                            ?.account_ids.filter(everyMonth)}
                          accounts={names}
                          onOpen={source.openTransactions}
                        />
                      )}
                    </Section>
                  ),
                }
              : undefined
          }
          coverage={(of, asOf = paced?.as_of) => {
            const period = of ?? (now ? month : undefined);
            return (
              <>
                {source.watches && (
                  <div
                    ref={watching}
                    tabIndex={-1}
                    hidden={section !== "Spending"}
                    className="rounded-[1.75rem] focus-visible:outline-2 focus-visible:outline-offset-2"
                  >
                    <Watching
                      watches={watches}
                      // Targets are for one month, so a quarter shows the latest one.
                      month={
                        period && /^\d{4}-\d{2}$/.test(period.period)
                          ? period.period
                          : undefined
                      }
                      onOpen={source.openTransactions}
                      onEdit={(watch) => ask({ watch })}
                    />
                  </div>
                )}
                {period && asOf && (
                  <PeriodCoverage
                    source={source}
                    accounts={names}
                    period={period}
                    asOf={asOf}
                    version={version}
                    known={
                      now && period.period === month?.period
                        ? covered
                        : undefined
                    }
                  />
                )}
              </>
            );
          }}
        />
        {section === "Spending" && view === "History" && (
          <details
            open={expanded}
            onToggle={(e) => expandTotals(e.currentTarget.open)}
          >
            <summary className="min-h-11 w-fit cursor-pointer rounded-xl px-3 py-3 text-sm font-semibold text-action focus-visible:outline-2 focus-visible:outline-offset-2">
              Period totals
            </summary>
            {expanded && (
              <PeriodTotals
                source={source}
                flow={history.request}
                accounts={names}
                expand={expand}
                version={version}
              />
            )}
          </details>
        )}
      </div>
      {section === "Forecast" &&
        (forecast.answer === undefined ? (
          <LoadingTile name="Looking ahead" />
        ) : forecast.answer ? (
          <LookingAhead
            forecast
            {...forecast.answer}
            open={source.openPayment}
            show={show}
            loadMonth={source.loadAheadMonth}
          />
        ) : (
          <FailedTile name="Looking ahead">
            <Retry name="Forecast" retry={forecast.retry} />
          </FailedTile>
        ))}
      {section === "Forecast" && source.cashAhead && (
        <div className="mt-4">
          <CashAheadTile
            source={source.cashAhead}
            accounts={names}
            first={cashAccount}
            onArrived={arrived}
            version={paydays}
            onChange={planChanged}
          />
        </div>
      )}
      {section === "Forecast" && source.paydays && (
        <div className="mt-4">
          <ExpectedIncome
            source={source.paydays}
            accounts={names}
            onOpen={source.openTransactions}
            onChange={paydaysChanged}
          />
        </div>
      )}
      {section === "Forecast" && source.goals && (
        <div className="mt-4">
          <SavingsGoals source={source.goals} onChange={planChanged} />
        </div>
      )}
      {section === "Forecast" && source.monthlyPlan && (
        <div className="mt-4">
          <MonthlyPlanTile
            source={source.monthlyPlan}
            accounts={names}
            version={paydays + planned}
          />
        </div>
      )}
      <p role="status" className="sr-only">
        {said}
      </p>
      {dialog}
      {asked && source.watches && (
        <WatchForm
          asked={asked}
          known={watchList}
          loading={watches.loading}
          source={source.watches}
          onSaved={(message) => {
            say(message);
            changed.current = true;
            watches.refresh();
          }}
          onClose={(failed) => {
            ask(undefined);
            if (failed) watches.refresh();
          }}
        />
      )}
    </div>
  );
}

function monthOf({ month }: Pace) {
  return {
    period: month,
    start: month + "-01",
    end: addMonths(month, 1) + "-01",
  };
}

type Covered = Pick<Period, "period" | "start" | "end">;

function loadCoverage(source: OverviewSource, period: Covered, asOf: string) {
  return source.loadCashFlow({
    start: period.start.slice(0, 7),
    // The API rejects a quarter or year ending in the future.
    ...(period.end <= asOf.slice(0, 10) && { end: period.end.slice(0, 7) }),
  });
}

// Coverage and exclusions belong to the selected calendar period.
function PeriodCoverage({
  period,
  asOf,
  source,
  accounts,
  version,
  known,
}: {
  period: Covered;
  asOf: string;
  source: OverviewSource;
  accounts: AccountNames;
  version: number;
  /** The answer, where it is used above too. */
  known?: Pick<
    ReturnType<
      typeof useAnswers<Awaited<ReturnType<OverviewSource["loadCashFlow"]>>>
    >,
    "answer" | "retry"
  >;
}) {
  const own = useAnswers(
    known ? undefined : period.period,
    () => loadCoverage(source, period, asOf),
    version,
  );
  const { answer, retry } = known ?? own;
  if (answer === undefined)
    return (
      <p role="status" className="min-h-11 text-sm text-muted">
        Loading account coverage…
      </p>
    );
  if (!answer) return <Retry name="Account coverage" retry={retry} />;
  return (
    <div className="space-y-2">
      <PossibleCopies warnings={answer.warnings} />
      <SpendingNotes report={answer} accounts={accounts} />
      <Coverage report={answer} accounts={accounts} />
    </div>
  );
}
