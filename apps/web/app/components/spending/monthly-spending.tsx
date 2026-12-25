"use client";

import type { components } from "@finance/api-client";
import {
  useMemo,
  useRef,
  useState,
  useTransition,
  type ReactNode,
} from "react";
import { ChartTable } from "../charts/chart-panel";
import { toPlotNumber } from "../charts/charts-format";
import { buildCashFlowView } from "../charts/charts-views";
import { Ground, HillsScene } from "../hills/hills-scene";
import {
  Coverage,
  PossibleCopies,
  type AccountNames,
} from "../overview/coverage";
import { money } from "../overview/format";
import { transactionsLink } from "../overview/period";
import { Categories, SpendingNotes } from "../overview/spending";
import { FailedTile, LoadingTile, SceneAmount, Tile } from "../overview/tile";
import { Section } from "../report";
import {
  loadLatestMonth,
  loadSpending,
  type SpendingRequests,
  type SpendingSource,
} from "./source";

type CashFlow = components["schemas"]["CashFlow"];
type Month = CashFlow["months"][number];

const tile =
  "relative flex min-h-[23rem] flex-col overflow-hidden rounded-[1.75rem] bg-peach sm:min-h-[27rem]";
const head = "relative z-10 p-5 pb-0 sm:p-8 sm:pb-0";

/** What goes after a month that is not over, or that lacks something. */
function monthState({ as_of }: CashFlow, { period, partial }: Month) {
  // The report is read during the month, or before it for a date in the future.
  return (
    (as_of.slice(0, 7) <= period ? " so far" : "") +
    (partial ? " (partial)" : "")
  );
}

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className={tile}>
      <div className={head + " max-w-xl"}>{children}</div>
      <div className="relative min-h-32 flex-1">
        <Ground />
      </div>
    </div>
  );
}

export function SpendingScene({
  report,
  accounts = null,
  announce = true,
}: {
  /** Left out while loading. */
  report?: CashFlow;
  accounts?: AccountNames;
  announce?: boolean;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const view = useMemo(
    () =>
      report &&
      buildCashFlowView(
        { currency: report.currency, months: report.months },
        "en-US",
      ),
    [report],
  );
  const months = useMemo(
    () =>
      (report && view ? report.months : []).map(({ spending }, index) => ({
        name: view!.rows[index].label,
        value: toPlotNumber(spending),
        amount: money(spending, report!.currency),
      })),
    [report, view],
  );
  const drawn = months.some(({ value }) => value !== null);

  function read(index: number) {
    const { income, spending } = report!.months[index];
    return {
      state: monthState(report!, report!.months[index]),
      spending,
      income:
        income === null
          ? "What came in is unavailable"
          : `${money(income, report!.currency)} came in`,
    };
  }
  const month = months.length > 0 && read(selected ?? months.length - 1);

  return (
    <div className="scene">
      <div className={tile}>
        <div className={head + " @container"}>
          <h2 className="font-semibold sm:text-lg">
            {month
              ? `Spent in ${months[selected ?? months.length - 1].name}${month.state}`
              : "Spending"}
          </h2>
          <SceneAmount amount={month ? month.spending : undefined} />
          <p
            className="figure mt-2 min-h-lh sm:text-lg"
            role={!report && announce ? "status" : undefined}
          >
            {report ? month && month.income : "Loading spending…"}
          </p>
        </div>
        <div className="relative mt-8 min-h-44 flex-1 sm:mt-6">
          {drawn ? (
            <HillsScene
              label="Spending by month"
              tone="peach"
              fromZero
              months={months}
              currency={report!.currency}
              selected={selected}
              onSelect={setSelected}
              describe={(index) => {
                const { spending, state, income } = read(index);
                return spending === null
                  ? `Spending is unavailable. ${income}`
                  : `${money(spending, report!.currency)} spent${state}. ${income}`;
              }}
            />
          ) : (
            <Ground />
          )}
        </div>
      </div>
      {/* As tall as it will be, so that nothing below moves when the figures arrive. */}
      <div className="mt-3 flex min-h-34 flex-wrap content-start gap-x-8 text-sm leading-6 text-muted *:open:basis-full sm:min-h-19 sm:px-2">
        {report && (
          <>
            <p className="basis-full">
              All accounts. The search and filters below do not change it.
              {!drawn &&
                " No spending is known for these months yet. The hills appear once an account has posted transactions in USD."}
            </p>
            <PossibleCopies warnings={report.warnings} />
            <Coverage report={report} accounts={accounts} />
            {drawn && view && (
              <ChartTable
                view={view}
                title="Monthly cash flow"
                currency={report.currency}
                open={false}
                notes={view.statements}
                className="text-ink"
              />
            )}
          </>
        )}
      </div>
    </div>
  );
}

const monthName = new Intl.DateTimeFormat("en-US", {
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

/** Where the money of one month went. */
export function MonthCategories({
  report,
  accounts,
  signedIn = false,
}: {
  report: CashFlow;
  accounts: AccountNames;
  signedIn?: boolean;
}) {
  const [month] = report.months;
  const name = monthName.format(new Date(month.period + "-01"));
  return (
    <Tile
      name={`Where ${name} went${monthState(report, month)}`}
      size="Categories"
    >
      {report.categories.length > 0 ? (
        <Categories
          wide
          items={report.categories}
          href={
            signedIn
              ? undefined
              : (category) => transactionsLink(report.months, category)
          }
        />
      ) : (
        <p className="mt-3 text-sm leading-6 text-muted">
          {report.total.spending === null
            ? `No spending is known for ${name}.`
            : `No spending is counted in ${name}.`}
        </p>
      )}
      <div className="mt-auto space-y-3 pt-4">
        <SpendingNotes report={report} accounts={accounts} />
      </div>
    </Tile>
  );
}

export function PendingSpending({ announce = false }: { announce?: boolean }) {
  return (
    <div className="space-y-4 wrap-anywhere">
      <SpendingScene announce={announce} />
      <LoadingTile name="Categories" announce={announce} />
    </div>
  );
}

/** Both requests, and how to ask again. */
export function useSpending(source: SpendingSource, initial: SpendingRequests) {
  const [requests, setRequests] = useState(initial);
  const [, startTransition] = useTransition();
  // Can be ahead of what is on screen while a refresh waits for its answers.
  const newest = useRef(initial);
  function ask(next: SpendingRequests) {
    newest.current = next;
    setRequests(next);
  }
  return {
    ...requests,
    retryFlow: () => ask(loadSpending(source)),
    retryMonth: () => {
      const { flow } = newest.current;
      ask({ flow, month: loadLatestMonth(source, flow) });
    },
    /** After a change to a transaction. The old figures stay until the new ones arrive. */
    refresh: () => startTransition(() => ask(loadSpending(source))),
  };
}

export function MonthlySpending({
  flow,
  month,
  retryFlow,
  retryMonth,
  accounts,
  signedIn,
}: Omit<ReturnType<typeof useSpending>, "refresh"> & {
  accounts: AccountNames;
  signedIn?: boolean;
}) {
  return (
    <Section
      request={flow}
      retry={retryFlow}
      name="Spending"
      fallback={<PendingSpending announce />}
      failureWrapper={Frame}
    >
      {(report) =>
        report.coverage.total === 0 ? null : (
          <div className="space-y-4 wrap-anywhere">
            <SpendingScene report={report} accounts={accounts} />
            <Section
              request={month}
              retry={retryMonth}
              name="Categories"
              fallback={<LoadingTile name="Categories" />}
              failureWrapper={FailedTile}
            >
              {(categories) => (
                <MonthCategories
                  report={categories}
                  accounts={accounts}
                  signedIn={signedIn}
                />
              )}
            </Section>
          </div>
        )
      }
    </Section>
  );
}
