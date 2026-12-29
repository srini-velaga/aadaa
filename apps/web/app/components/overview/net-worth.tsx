"use client";

import type { components } from "@finance/api-client";
import { useMemo, useState, type ReactNode } from "react";
import { ChartHelp, ChartTable } from "../charts/chart-panel";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import { readNetWorth } from "../charts/charts-views";
import { Ground } from "../hills/ground";
import { HillsScene } from "../hills/hills-scene";
import { Birds } from "../hills/birds";
import { Sun } from "../hills/sun";
import { scaleOf } from "../hills/hills";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { money, signed } from "./format";
import { SceneAmount } from "./tile";

type Schema = components["schemas"];
type Overview = Schema["Overview"];
type Change = Schema["PointChange"];
type Estimate = Schema["EstimatedHistory"];
/** Estimated months carry both, and an older API sends neither. */
type Point = Schema["NetWorthPoint"] &
  Partial<Pick<Schema["EstimatedPoint"], "estimated">>;

const tile =
  "relative flex min-h-[31.5rem] flex-col overflow-hidden rounded-[1.75rem] bg-mint sm:min-h-[34rem]";
const head = "relative z-10 p-5 pb-0 sm:p-8 sm:pb-0";

// Reserve the top line on phones and the right edge on wider screens.
const skySpace = "sm:pr-[calc(6%+14rem)]";
function Sky() {
  return (
    <>
      <Sun />
      <Birds className="right-19 top-6 w-12 sm:right-[calc(6%+8.5rem)] sm:top-12 sm:w-20" />
    </>
  );
}

/** The tile without figures, for a failure or a first step in the same place. */
export function NetWorthFrame({ children }: { children: ReactNode }) {
  return (
    <div className={tile}>
      <div className="[&_circle]:animate-none! [&_g]:animate-none!">
        <Sky />
      </div>
      <div className={`${head} ${skySpace} max-sm:pt-18 max-w-xl`}>
        {children}
      </div>
      <div className="relative min-h-40 flex-1">
        <Ground />
      </div>
    </div>
  );
}

function changeText({ amount, percent }: Change) {
  if (amount === null) return null;
  return (
    signed(amount, money(amount)) +
    (percent === null ? "" : ` (${signed(percent)}%)`)
  );
}

interface Told {
  value?: string;
  note: string;
  /** For screen readers only. */
  unseen?: string;
}

/**
 * The estimate that the hills show, if any. One without the investments is another figure
 * than the total above, so it shows only when the owner asks for it (RKI-209). An API
 * from before RKI-188 sends none.
 */
function shownEstimate(report?: Overview, cash = false): Estimate | null {
  const estimate = report?.estimated_history ?? null;
  return estimate?.covers === "cash_and_cards" && !cash ? null : estimate;
}

/** What the hills show, estimated from transactions where a bank has no balance yet. */
function historyOf(
  report: Overview,
  estimate: Estimate | null,
): readonly Point[] {
  return estimate?.history ?? report.history;
}

/** The last month can have a partial total that the history leaves out. */
function isPartialTotal(
  report: Overview,
  estimate: Estimate | null,
  index: number,
) {
  return (
    !estimate &&
    index === report.history.length - 1 &&
    report.history[index].amount === null &&
    report.net_worth !== null
  );
}

/** Both the words that show and the ones that a screen reader hears for a month. */
function monthChange(
  report: Overview,
  cash: boolean,
  names: string[],
  index: number,
) {
  const estimate = shownEstimate(report, cash);
  const history = historyOf(report, estimate);
  const { amount, change } = history[index];
  const { baseline, since } = report.change;
  const earlier = index === 0 ? date(since) : names[index - 1];
  // The estimate comes without its amount on the day before the first month.
  const first = estimate ? undefined : baseline;
  const known = index === 0 ? first : history[index - 1].amount;
  if (isPartialTotal(report, estimate, index))
    return { note: "Not every account has a figure, so it is not drawn" };
  if (amount === null) return { note: `No data for ${names[index]}` };
  if (known === null) return { note: `No figure for ${earlier} to compare` };
  // An API from before RKI-127 does not send the change of each month.
  if (!change) return { note: "Change unavailable" };
  const value = changeText(change);
  // The name of an estimated month says it already.
  const said = history[index].estimated ? "" : estimated(change);
  if (known === undefined && !value)
    return { note: `Not compared with ${earlier}` };
  return value
    ? { value, note: `from ${earlier}${said}` }
    : { note: `Not compared with ${earlier}, when other accounts counted` };
}

/** A change is an estimate as soon as one of its two days is. */
function estimated(change: Change & { estimated?: boolean }) {
  return change.estimated ? ", estimated" : "";
}

/**
 * Where the history of the same accounts as now begins, if the API can tell. Older ones
 * do not send the change to the end.
 */
function startOf(history: readonly Point[], names: string[]) {
  if (history[history.length - 1]?.amount == null) return null;
  const first = history.findIndex(
    ({ change_to_end }) => change_to_end?.amount != null,
  );
  return first < 0 ? null : `History starts ${names[first]}`;
}

/**
 * The change over the period, which only the API can tell. That it is estimated shows in
 * the dashed line, so only screen readers get the word.
 */
function periodChange(report: Overview, cash: boolean, names: string[]): Told {
  const estimate = shownEstimate(report, cash);
  const history = historyOf(report, estimate);
  const starts = startOf(history, names);
  if (estimate) {
    const { change, covers } = estimate;
    const value = change && changeText(change);
    const what = covers === "cash_and_cards" ? "in cash minus cards " : "";
    if (value)
      return {
        value,
        note: `${what}since ${date(change.since)}`,
        unseen: estimated(change),
      };
    if (starts) return { note: starts };
    const partial = history[history.length - 1]?.amount === null;
    return {
      value: "Change unavailable",
      note: `since ${date(report.change.since)}, ${partial ? "as the total is now partial" : "as no earlier day has the same accounts"}`,
    };
  }
  const { since, baseline } = report.change;
  const value = changeText(report.change);
  if (value) return { value, note: `since ${date(since)}` };
  if (starts) return { note: starts };
  const end = history[history.length - 1]?.amount ?? null;
  const reason =
    baseline === null
      ? "which has no figure"
      : end === null
        ? report.net_worth === null
          ? "as there is no figure now"
          : "as the total is now partial"
        : "when other accounts counted";
  return {
    value: "Change unavailable",
    note: `since ${date(since)}, ${reason}`,
  };
}

/** The last month, if it was not over when the report was read. */
function openMonth({ interval, day, as_of }: Overview) {
  const month = day.slice(0, 7);
  return interval === "month" && as_of.slice(0, 7) <= month ? month : null;
}

export function NetWorth({
  report,
  announce = true,
  children,
}: {
  /** Left out while loading. */
  report?: Overview;
  announce?: boolean;
  /** What the figure covers, below the tile, given the estimate that shows. */
  children?: (estimate: Estimate | null) => ReactNode;
}) {
  const [cash, setCash] = useState(false);
  const [picked, setPicked] = useState<{
    index: number;
    of?: Overview;
    cash: boolean;
  }>();
  // Another report or history has other months.
  const selected =
    picked && picked.of === report && picked.cash === cash
      ? picked.index
      : null;
  const hasCash = report?.estimated_history?.covers === "cash_and_cards";
  const estimate = useMemo(() => shownEstimate(report, cash), [report, cash]);
  const history: readonly Point[] | undefined =
    estimate?.history ?? report?.history;
  const name =
    estimate?.covers === "cash_and_cards" ? "Cash minus cards" : "Net worth";
  const currency = report?.currency ?? "USD";
  const interval = report?.interval ?? "month";
  const view = useMemo(
    () =>
      history &&
      readNetWorth({ currency, interval, points: history }, "en-US", name),
    [history, currency, interval, name],
  );
  const months = useMemo(
    () =>
      (history ?? []).map(({ amount, period, estimated, change }, index) => ({
        name: view?.rows[index].label ?? "",
        short: interval === "day" ? String(+period.slice(-2)) : undefined,
        value: toPlotNumber(amount),
        amount: money(amount, currency),
        estimated,
        // Also between reported days, where another account starts. An API from before
        // RKI-127 does not send the change.
        cut: change?.amount === null,
      })),
    [history, view, interval, currency],
  );
  const known = history?.some(({ amount }) => amount !== null);
  const drawn = view && known;
  const scale = scaleOf(months.map(({ value }) => value));

  function read(index: number) {
    const { amount, partial, period, estimated } = history![index];
    const total = isPartialTotal(report!, estimate, index);
    const names = view!.rows.map(({ label }) => label);
    const states = [
      estimated && amount !== null && "estimated",
      (total || (partial && amount !== null)) && "partial",
    ].filter(Boolean);
    return {
      amount: total ? report!.net_worth : amount,
      state:
        (period === openMonth(report!) ? " so far" : "") +
        (states.length > 0 ? ` (${states.join(", ")})` : ""),
      change: { value: "", ...monthChange(report!, cash, names, index) },
    };
  }
  function describe(index: number) {
    const { amount, state, change } = read(index);
    const parts = [change.value, change.note].filter(Boolean).join(" ");
    return `${money(amount, currency)}${state}. ${parts}`;
  }
  const month = report && view && selected !== null ? read(selected) : null;
  const change: Told | undefined =
    month?.change ??
    (report &&
      periodChange(
        report,
        cash,
        view!.rows.map(({ label }) => label),
      ));

  return (
    <div className="scene">
      <div className={tile}>
        {report && <Sky />}
        <div className={`${head} ${skySpace} @container`}>
          <h2 className="font-semibold max-sm:min-h-12 max-sm:pr-28 sm:text-lg">
            Net worth
          </h2>
          <SceneAmount amount={report && report.net_worth} />
          {change ? (
            <>
              <p className="mt-1 text-sm">Cash + investments − debt</p>
              {/* Its own part, because it can speak of another figure than the one above. */}
              <div className="mt-3 border-t border-ink/15 pt-1">
                <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-3">
                  <h3 className="text-sm font-semibold">History</h3>
                  {hasCash && (
                    <button
                      type="button"
                      aria-pressed={cash}
                      onClick={() => setCash(!cash)}
                      className="min-h-11 rounded-full border border-ink/25 px-4 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-pressed:border-ink aria-pressed:bg-ink aria-pressed:text-white"
                    >
                      Cash minus cards
                    </button>
                  )}
                </div>
                {/* Its words take more lines for a month, and the hills must not move. */}
                <p className="figure min-h-[3lh] text-sm sm:text-base">
                  {month && (
                    <span data-part="picked" className="block">
                      {months[selected!].name}
                      {month.state}:{" "}
                      <strong>{money(month.amount, currency)}</strong>
                    </span>
                  )}
                  {change.value && (
                    <>
                      <strong>{change.value}</strong>{" "}
                    </>
                  )}
                  {change.note}
                  {change.unseen && (
                    <span className="sr-only">{change.unseen}</span>
                  )}
                </p>
              </div>
            </>
          ) : (
            <p
              className="mt-2 sm:text-lg"
              role={announce ? "status" : undefined}
            >
              Loading net worth…
            </p>
          )}
        </div>
        <div className="relative mt-6 min-h-52 flex-1 sm:mt-4">
          {drawn ? (
            <HillsScene
              label={`${name} by ${interval}`}
              unit={interval}
              months={months}
              currency={currency}
              selected={selected}
              onSelect={(index) =>
                setPicked(
                  index === null ? undefined : { index, of: report, cash },
                )
              }
              describe={describe}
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
            <p className="basis-full text-[0.8125rem] sm:text-sm sm:leading-6">
              As of <time dateTime={report.day}>{date(report.day)}</time>
              {report.oldest_balance && report.oldest_balance < report.day && (
                <strong className="text-warning"> · Stale</strong>
              )}
              {scale && scale.low !== 0 && (
                <>
                  . The hills start at{" "}
                  {axisFormatter(
                    [scale.low, scale.high],
                    currency,
                    "en-US",
                  )(scale.low)}
                  , not zero.
                </>
              )}
              {estimate &&
                drawn &&
                `${scale?.low === 0 ? "." : ""} The dashed line is an estimate.`}
            </p>
            {!known && report.net_worth === null && (
              <p className="basis-full">
                No net worth is known for this period yet. The hills appear once
                an account has a balance in USD.
              </p>
            )}
            {children?.(estimate)}
            {drawn && (
              <ChartTable
                view={{
                  ...view,
                  rows: view.rows.map((row, index) =>
                    history?.[index].period === openMonth(report)
                      ? { ...row, label: `${row.label} so far` }
                      : row,
                  ),
                }}
                title={name}
                currency={currency}
                open={false}
                notes={view.statements}
                className="text-ink"
              />
            )}
            {drawn && (
              <ChartHelp title={name}>
                History changes. The total stays the same.
              </ChartHelp>
            )}
          </>
        )}
      </div>
    </div>
  );
}
