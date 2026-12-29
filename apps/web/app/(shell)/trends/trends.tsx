"use client";

import { useState } from "react";
import { useCashFlow, View } from "../../components/cash-flow-view";
import type { Period } from "../../components/cash-flow-view/model";
import { returningSelection } from "../../components/cash-flow-view/return";
import { useAnswers } from "../../components/cash-flow-view/requests";
import { knownAlerts } from "../../components/overview/alert-model";
import { Balances } from "../../components/overview/balances";
import { SpendingNotes } from "../../components/overview/spending";
import {
  Coverage,
  PossibleCopies,
  type AccountNames,
} from "../../components/overview/coverage";
import { LookingAhead } from "../../components/overview/looking-ahead";
import { NetWorth, NetWorthFrame } from "../../components/overview/net-worth";
import { monthRange } from "../../components/overview/period";
import type {
  OverviewSource,
  OverviewRequests,
} from "../../components/overview/reports";
import { FailedTile, LoadingTile } from "../../components/overview/tile";
import { Retry, Section, useAnswer, useRequest } from "../../components/report";
import { PageTitle } from "../../components/shell";
import {
  Frame,
  SpendingScene,
} from "../../components/spending/monthly-spending";
import { PaceScene, type Pace } from "../../components/spending/pace";

const spendingViews = ["This month", "History"] as const;
type SpendingChoice = (typeof spendingViews)[number];

const sections = ["Spending", "Cash flow", "Forecast", "Net worth"] as const;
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
        className="mb-4 grid grid-cols-2 gap-1 rounded-[1.75rem] bg-white p-1 sm:flex sm:w-fit"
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
    <div role="group" aria-label="Spending view" className="mb-2 flex gap-1">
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
  signedIn = false,
}: Pick<OverviewRequests, "flow" | "accounts" | "alerts"> & {
  pace: ReturnType<OverviewSource["loadPace"]>;
  source: OverviewSource;
  signedIn?: boolean;
}) {
  const [section, choose] = useState<Choice>(() => {
    const saved = returningSelection(source);
    return saved ? (saved.section ?? "Forecast") : "Spending";
  });
  const names = useAnswer(accounts) ?? null;
  const list = useAnswer(alerts);
  const spendingAlerts = list ? knownAlerts(list) : [];
  const { dialog, show } = useCashFlow(source, spendingAlerts, "Forecast");
  const history = useRequest(flow, source.loadCashFlow);
  const forecast = useAnswers(
    section === "Forecast" ? section : undefined,
    source.loadAhead,
  );
  const worth = useAnswers(
    section === "Net worth" ? section : undefined,
    source.loadOverview,
  );
  const thisMonth = useRequest(pace, source.loadPace);
  const known = useAnswer(thisMonth.request);
  // The history is there for a month that nothing is known about yet, and where the pace
  // could not be loaded. The demo's API can also be too old to have one.
  const usable = known === undefined || !!known?.through;
  const [chosen, chooseView] = useState<SpendingChoice>();
  const view = chosen ?? (usable ? "This month" : "History");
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
              {(report) => (
                <SpendingScene trends report={report} accounts={names} />
              )}
            </Section>
          )}
        </div>
        <View
          section={section === "Cash flow" ? section : "Spending"}
          source={source}
          alerts={spendingAlerts}
          coverage={(period, asOf) =>
            // Not twice, where the scene has the same month.
            (section !== "Spending" ||
              view !== "This month" ||
              period.period !== known?.month) && (
              <PeriodCoverage
                source={source}
                accounts={names}
                period={period}
                asOf={asOf}
              />
            )
          }
        />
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
      {section === "Net worth" &&
        (worth.answer === undefined ? (
          <NetWorth />
        ) : worth.answer ? (
          <Balances
            report={worth.answer}
            accounts={names}
            signedIn={signedIn}
          />
        ) : (
          <NetWorthFrame>
            <Retry name="Net worth" retry={worth.retry} />
          </NetWorthFrame>
        ))}
      {dialog}
    </div>
  );
}

function monthOf({ month }: Pace) {
  const { start, end } = monthRange(month);
  return { period: month, start: start + "-01", end: end + "-01" };
}

// Coverage and exclusions belong to the selected calendar period, even outside the hills.
function PeriodCoverage({
  period,
  asOf,
  source,
  accounts,
}: {
  period: Pick<Period, "period" | "start" | "end">;
  asOf: string;
  source: OverviewSource;
  accounts: AccountNames;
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
      <Coverage report={answer} accounts={accounts} />
    </div>
  );
}
