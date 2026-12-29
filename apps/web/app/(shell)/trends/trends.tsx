"use client";

import { PeriodTotals } from "./period-totals";
import type { components } from "@finance/api-client";
import { useEffect, useState } from "react";
import { useCashFlow, View } from "../../components/cash-flow-view";
import type { Period } from "../../components/cash-flow-view/model";
import {
  arrivingAlert,
  clearAlert,
  returningSelection,
} from "../../components/cash-flow-view/return";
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
import type {
  OverviewSource,
  OverviewRequests,
} from "../../components/overview/reports";
import { ExpectedIncome } from "../../components/paydays/expected-income";
import { FailedTile, LoadingTile } from "../../components/overview/tile";
import { Retry, Section, useAnswer, useRequest } from "../../components/report";
import { PageTitle } from "../../components/shell";
import {
  Frame,
  SpendingScene,
} from "../../components/spending/monthly-spending";

type CashFlowReport = components["schemas"]["CashFlow"];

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

export function PendingTrends() {
  return (
    <>
      <Picker section="Spending" />
      <SpendingScene announce={false} />
      <LoadingTile name="Spending" announce={false} />
    </>
  );
}

export function Trends({
  source,
  flow,
  accounts,
  alerts,
  signedIn = false,
}: Pick<OverviewRequests, "flow" | "accounts" | "alerts"> & {
  source: OverviewSource;
  signedIn?: boolean;
}) {
  const [alert] = useState(() => arrivingAlert(source));
  useEffect(() => clearAlert(), []);
  const [saved] = useState(() => returningSelection(source));
  // The full screen view opens from the totals or from the forecast.
  const [expanded, expandTotals] = useState(
    !!saved && !saved.section && saved.from !== "Forecast",
  );
  const [section, choose] = useState<Choice>(() => {
    if (alert) return "Cash flow";
    if (!saved || expanded) return "Spending";
    return saved.section ?? "Forecast";
  });
  const names = useAnswer(accounts) ?? null;
  const list = useAnswer(alerts);
  const known = list ? knownAlerts(list) : [];
  const { dialog, show, expand } = useCashFlow(
    source,
    known,
    section === "Forecast" ? section : "Trends",
  );
  const history = useRequest(flow, source.loadCashFlow);
  const shown = useAnswer(history.request);
  const forecast = useAnswers(
    section === "Forecast" ? section : undefined,
    source.loadAhead,
  );
  const worth = useAnswers(
    section === "Net worth" ? section : undefined,
    source.loadOverview,
  );
  const calendar = section === "Spending" || section === "Cash flow";
  return (
    <div className="wrap-anywhere">
      <Picker section={section} choose={choose} />
      <div hidden={!calendar} className="space-y-4">
        <div hidden={section !== "Spending"}>
          <Section
            {...history}
            name="Spending history"
            fallback={<SpendingScene />}
            failureWrapper={Frame}
          >
            {(report) => <SpendingScene report={report} accounts={names} />}
          </Section>
        </div>
        <View
          target={alert}
          section={section === "Cash flow" ? section : "Spending"}
          source={source}
          alerts={known}
          coverage={(period, asOf) => (
            <PeriodCoverage
              source={source}
              accounts={names}
              period={period}
              asOf={asOf}
              above={section === "Spending" ? (shown ?? undefined) : undefined}
            />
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
      {section === "Forecast" && source.paydays && (
        <div className="mt-4">
          <ExpectedIncome source={source.paydays} accounts={names} />
        </div>
      )}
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

// Coverage and exclusions belong to the selected calendar period, even outside the hills.
function PeriodCoverage({
  period,
  asOf,
  source,
  accounts,
  above,
}: {
  period: Period;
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
