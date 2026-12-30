"use client";

import { PeriodTotals } from "./period-totals";
import type { components } from "@finance/api-client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useCashFlow, View } from "../../components/cash-flow-view";
import type { Period } from "../../components/cash-flow-view/model";
import {
  arrivingAccount,
  arrivingAlert,
  clearAccount,
  clearAlert,
  rememberSelection,
  returningSelection,
} from "../../components/cash-flow-view/return";
import { useAnswers } from "../../components/cash-flow-view/requests";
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
import {
  Frame,
  SpendingScene,
} from "../../components/spending/monthly-spending";
import { Review } from "../../components/recap/recap";
import { PaceScene, type Pace } from "../../components/spending/pace";

const spendingViews = ["This month", "History"] as const;
type SpendingChoice = (typeof spendingViews)[number];

type CashFlowReport = components["schemas"]["CashFlow"];

const sections = ["Spending", "Cash flow", "Review", "Forecast"] as const;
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
        className="mb-4 grid grid-cols-[repeat(auto-fit,minmax(max(5.5rem,40%),1fr))] gap-1 rounded-[1.75rem] bg-white p-1 sm:flex sm:w-fit"
      >
        {sections.map((name) => (
          <button
            key={name}
            disabled={!choose}
            aria-pressed={name === section}
            className="min-h-11 rounded-full px-4 font-semibold transition-colors hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 aria-pressed:bg-ink aria-pressed:text-white forced-colors:aria-pressed:outline-2"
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
}: Pick<OverviewRequests, "flow" | "accounts" | "alerts"> & {
  pace: ReturnType<OverviewSource["loadPace"]>;
  source: OverviewSource;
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
  // The full screen view opens from the totals, a review or the forecast.
  const [expanded, expandTotals] = useState(
    !!saved &&
      !saved.section &&
      saved.from !== "Forecast" &&
      saved.from !== "Review",
  );
  const [section, choose] = useState<Choice>(() => {
    if (alert) return "Cash flow";
    if (cashAccount) return "Forecast";
    if (saved && !expanded)
      return saved.section ?? (saved.from === "Review" ? "Review" : "Forecast");
    return "Spending";
  });
  const [reviewed, review] = useState(() => {
    if (saved?.from === "Review") return saved.opened;
    return saved?.section === "Review" ? saved.period : undefined;
  });
  const names = useAnswer(accounts) ?? null;
  const list = useAnswer(alerts);
  const spendingAlerts = list ? knownAlerts(list) : [];
  const { dialog, show, expand } = useCashFlow(
    source,
    spendingAlerts,
    section === "Forecast" || section === "Review" ? section : "Trends",
  );
  const history = useRequest(flow, source.loadCashFlow);
  const shown = useAnswer(history.request);
  const forecast = useAnswers(
    section === "Forecast" ? section : undefined,
    source.loadAhead,
  );
  const recaps = useAnswers(
    section === "Review" ? section : undefined,
    source.loadRecaps,
  );
  const thisMonth = useRequest(pace, source.loadPace);
  const paced = useAnswer(thisMonth.request);
  // The history is there for a month that nothing is known about yet, and where the pace
  // could not be loaded. The demo's API can also be too old to have one.
  const usable = paced === undefined || !!paced?.through;
  const [chosen, chooseView] = useState<SpendingChoice>();
  const view = chosen ?? (usable ? "This month" : "History");
  const watches = useWatches(source.watches);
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
        <div hidden={section !== "Spending"}>
          <SpendingPicker view={view} choose={chooseView} />
          {view === "This month" ? (
            <Section
              {...thisMonth}
              name="Spending this month"
              fallback={<PaceScene />}
              failureWrapper={Frame}
            >
              {(report) => (
                <PaceScene
                  pace={report}
                  accounts={names}
                  onOpen={source.openTransactions}
                >
                  <PeriodCoverage
                    source={source}
                    accounts={names}
                    period={monthOf(report)}
                    asOf={report.as_of}
                  />
                </PaceScene>
              )}
            </Section>
          ) : (
            <Section
              {...history}
              name="Spending history"
              fallback={<SpendingScene />}
              failureWrapper={Frame}
            >
              {(report) => <SpendingScene report={report} accounts={names} />}
            </Section>
          )}
        </div>
        <View
          target={alert}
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
          coverage={(period, asOf) => (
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
              {/* Not twice, where the scene has the same month. */}
              {period &&
                (section !== "Spending" ||
                  view !== "This month" ||
                  period.period !== paced?.month) && (
                  <PeriodCoverage
                    source={source}
                    accounts={names}
                    period={period}
                    asOf={asOf}
                    above={
                      section === "Spending" && view === "History"
                        ? (shown ?? undefined)
                        : undefined
                    }
                  />
                )}
            </>
          )}
        />
        {section === "Spending" && (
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
              />
            )}
          </details>
        )}
      </div>
      {section === "Review" &&
        (recaps.answer === undefined ? (
          <LoadingTile name="Review" />
        ) : recaps.answer ? (
          <Review
            recaps={recaps.answer}
            accounts={names}
            month={reviewed}
            choose={review}
            show={show}
            onOpen={source.openTransactions}
            remember={(period) =>
              rememberSelection(source, {
                interval: "month",
                section,
                compare: false,
                period,
                selected: period,
              })
            }
          />
        ) : (
          <FailedTile name="Review">
            <Retry name="Monthly review" retry={recaps.retry} />
          </FailedTile>
        ))}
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

// Coverage and exclusions belong to the selected calendar period, even outside the hills.
function PeriodCoverage({
  period,
  asOf,
  source,
  accounts,
  above,
}: {
  period: Pick<Period, "period" | "start" | "end">;
  asOf: string;
  source: OverviewSource;
  accounts: AccountNames;
  /** The history over it already says what it covers, so the same is not said twice. */
  above?: CashFlowReport;
}) {
  const { answer, retry } = useAnswers(period.period, () =>
    source.loadCashFlow({
      start: period.start.slice(0, 7),
      // The API rejects a quarter or year ending in the future.
      ...(period.end <= asOf.slice(0, 10) && { end: period.end.slice(0, 7) }),
    }),
  );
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
      {!(above && sameCoverage(above, answer)) && (
        <Coverage report={answer} accounts={accounts} />
      )}
    </div>
  );
}

function sameCoverage(one: CashFlowReport, other: CashFlowReport) {
  const said = ({ coverage, warnings }: CashFlowReport) =>
    JSON.stringify([
      coverage.included,
      coverage.total,
      warnings
        .map(({ code, message, account_ids }) =>
          [code, message, ...account_ids].join(),
        )
        .sort(),
    ]);
  return said(one) === said(other);
}
