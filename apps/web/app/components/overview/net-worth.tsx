"use client";

import type { components } from "@finance/api-client";
import { Fragment, useMemo, useState, type ReactNode } from "react";
import { ChartHelp, ChartTable } from "../charts/chart-panel";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import { readNetWorth } from "../charts/charts-views";
import { Ground } from "../hills/ground";
import { HillsScene } from "../hills/hills-scene";
import { Birds } from "../hills/birds";
import { Sun } from "../hills/sun";
import { scaleOf } from "../hills/hills";
import { isDebt } from "../accounts/balance-label";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import {
  amountDirection,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { localToday, money, shortDate, signed } from "./format";
import {
  comparable,
  shapeOf,
  trackedSince,
  withoutTheEmptyStart,
  type FittedOverview,
} from "./history-range";
import { SceneAmount } from "./tile";

type Schema = components["schemas"];
type Overview = Schema["Overview"];
type Change = Schema["PointChange"];
type Estimate = Schema["EstimatedHistory"];
/** Estimated months carry both, and an older API sends neither. */
type Point = Schema["NetWorthPoint"] &
  Partial<Pick<Schema["EstimatedPoint"], "estimated">>;

type OnlyAccount = Pick<Schema["DemoAccount"], "kind" | "source">;

const tile = "relative flex flex-col overflow-hidden rounded-[1.75rem] bg-mint";
const head = "relative z-10 p-5 sm:p-8";
/** The hills get as much room as they have to say. */
const heights = { full: "min-h-44 sm:min-h-52", short: "min-h-36" };

// Reserve the top line on phones and the right edge on wider screens.
const skySpace = "sm:pr-[calc(6%+14rem)]";
function Sky() {
  return (
    <>
      <Sun />
      {/* At very large text the words need their place. */}
      <div className="absolute inset-x-0 top-0 @container">
        <Birds className="right-19 top-6 w-12 @max-[15rem]:hidden sm:right-[calc(6%+8.5rem)] sm:top-12 sm:w-20" />
      </div>
    </>
  );
}

/** The tile without figures, for a first step in the same place. */
export function NetWorthFrame({
  className = "min-h-80",
  landscape = <Ground />,
  children,
}: {
  className?: string;
  landscape?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className={`${tile} ${className}`}>
      <div className="[&_circle]:animate-none! [&_g]:animate-none!">
        <Sky />
      </div>
      <div className={`${head} ${skySpace} max-sm:pt-18 max-w-xl`}>
        {children}
      </div>
      <div className="relative min-h-24 flex-1">{landscape}</div>
    </div>
  );
}

/** As tall as while it loads, so that trying again moves nothing. */
export function FailedNetWorth({ children }: { children: ReactNode }) {
  return (
    <NetWorthFrame className="min-h-102 sm:min-h-113">{children}</NetWorthFrame>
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
export function shownEstimate(
  report?: Overview,
  cash = false,
): Estimate | null {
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
  history: readonly Point[],
  index: number,
) {
  return (
    !estimate &&
    index === history.length - 1 &&
    history[index].amount === null &&
    report.net_worth !== null
  );
}

/** Both the words that show and the ones that a screen reader hears for a month. */
function monthChange(
  report: Overview,
  estimate: Estimate | null,
  history: readonly Point[],
  names: string[],
  index: number,
) {
  const { amount, change } = history[index];
  // Nothing was known before that, so there is nothing to compare with either.
  if (index === 0 && history[0] !== historyOf(report, estimate)[0])
    return { note: "The first known balance" };
  const { baseline, since } = report.change;
  const earlier = index === 0 ? date(since) : names[index - 1];
  // The estimate comes without its amount on the day before the first month.
  const first = estimate ? undefined : baseline;
  const known = index === 0 ? first : history[index - 1].amount;
  if (isPartialTotal(report, estimate, history, index))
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
 * The change over what is drawn, which only the API can tell. Where another account
 * came later, it is the change since then. That it is estimated shows in the dashed line,
 * so only screen readers get the word.
 */
function periodChange(
  report: Overview,
  estimate: Estimate | null,
  history: readonly Point[],
  names: string[],
): Told | null {
  const change = estimate ? estimate.change : report.change;
  const what =
    estimate?.covers === "cash_and_cards" ? "in cash minus cards " : "";
  const told = (change: Change & { estimated?: boolean }, since: string) => {
    const value = changeText(change);
    return (
      value && {
        value,
        note: `${what}since ${since}`,
        unseen: estimated(change),
      }
    );
  };
  const period =
    change && told(change, date(change.since ?? report.change.since));
  if (period) return period;
  // The last point compares with itself. Older APIs do not send the change to the end.
  const first = history.findIndex(
    ({ change_to_end }, index) =>
      index < history.length - 1 && change_to_end?.amount != null,
  );
  if (history.at(-1)?.amount == null || first < 0) return null;
  return told(history[first].change_to_end!, names[first]) || null;
}

/** The last month, if it was not over when the report was read. */
function openMonth({ interval, day, as_of }: Overview) {
  const month = day.slice(0, 7);
  return interval === "month" && as_of.slice(0, 7) <= month ? month : null;
}

/**
 * What the figure is called. A part of the money is never called net worth.
 */
function nameOf(
  { coverage: { included, total }, net_worth }: Overview,
  only?: OnlyAccount,
) {
  if (only) {
    const name = `${getAccountTypeLabel(only.kind)} balance`;
    if (!isDebt(only.kind)) return name;
    const direction = amountDirection(net_worth ?? "0");
    return direction === "out"
      ? `${name} owed`
      : direction === "in"
        ? `${name} in your favor`
        : name;
  }
  if (included >= total || net_worth === null) return "Net worth";
  return included === 1 ? "Known balance" : "Known net worth";
}

/** One line for the date, the accounts and anything that makes the figure less sure. */
function About({ report, only }: { report: Overview; only?: OnlyAccount }) {
  const { as_of, oldest_balance, coverage, warnings } = report;
  const { included, total } = coverage;
  const byHand = only?.source === "manual";
  // The report's day also moves on with accounts that are not here any more.
  const day = (byHand && oldest_balance) || report.day;
  // The report's own clock is in UTC, which can already be on the next day.
  const today = day === as_of.slice(0, 10) || day === localToday();
  const has = (code: string) => warnings.some((one) => one.code === code);
  const facts = [
    byHand && "Updated by hand",
    today ? (
      byHand ? (
        "Today"
      ) : (
        "Updated today"
      )
    ) : (
      <>
        As of <time dateTime={day}>{date(day)}</time>
      </>
    ),
    byHand
      ? null
      : included < total
        ? `${included} of ${total} accounts included`
        : `${total} ${total === 1 ? "account" : "accounts"}`,
    oldest_balance &&
      oldest_balance < day &&
      `Oldest balance from ${shortDate(oldest_balance, day)}`,
    has("possible_copies") && "Possible copies left out",
    has("unsaved_transactions") && "Some transactions missing",
  ].filter(Boolean);
  return (
    <p data-part="about" className="mt-1.5 text-sm leading-6">
      {facts.map((fact, index) => (
        <Fragment key={index}>
          {index > 0 && " · "}
          {fact}
        </Fragment>
      ))}
    </p>
  );
}

export function NetWorth({
  report,
  announce = true,
  tall = false,
  only,
  missing,
  children,
}: {
  /** Left out while loading. */
  report?: FittedOverview;
  announce?: boolean;
  /** Another period needs all of the room, so this one keeps it. */
  tall?: boolean;
  /** The one account that there is, which names the figure until it has a history. */
  only?: OnlyAccount;
  /** What the figure leaves out, in the tile, because it must not be overlooked. */
  missing?: (estimate: Estimate | null) => ReactNode;
  /** What else there is to know, below the tile, given the estimate that shows. */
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
  // A young history is told by days, unless the months of the estimate are asked for.
  const drawnFrom = cash ? report : (report?.recent ?? report);
  const recent = !!report?.recent && drawnFrom === report.recent;
  const estimate = useMemo(
    () => shownEstimate(drawnFrom, cash),
    [drawnFrom, cash],
  );
  const history = useMemo<readonly Point[]>(() => {
    if (!drawnFrom) return [];
    const all = historyOf(drawnFrom, estimate);
    return recent ? comparable(all) : withoutTheEmptyStart(all);
  }, [drawnFrom, estimate, recent]);
  const name =
    estimate?.covers === "cash_and_cards" ? "Cash minus cards" : "Net worth";
  const currency = report?.currency ?? "USD";
  const interval = drawnFrom?.interval ?? "month";
  const shape = shapeOf(history, interval, recent);
  const single =
    shape === "none" && report?.net_worth != null ? only : undefined;
  const view = useMemo(
    () => readNetWorth({ currency, interval, points: history }, "en-US", name),
    [history, currency, interval, name],
  );
  const months = useMemo(
    () =>
      history.map(({ amount, period, estimated, change }, index) => ({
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
  const names = months.map(({ name }) => name);
  const scale = scaleOf(months.map(({ value }) => value));

  function read(index: number) {
    const { amount, partial, period, estimated } = history[index];
    const total = isPartialTotal(drawnFrom!, estimate, history, index);
    const states = [
      estimated && amount !== null && "estimated",
      (total || (partial && amount !== null)) && "partial",
    ].filter(Boolean);
    return {
      amount: total ? report!.net_worth : amount,
      state:
        (period === openMonth(drawnFrom!) ? " so far" : "") +
        (states.length > 0 ? ` (${states.join(", ")})` : ""),
      change: {
        value: "",
        ...monthChange(drawnFrom!, estimate, history, names, index),
      },
    };
  }
  function describe(index: number) {
    const { amount, state, change } = read(index);
    const parts = [change.value, change.note].filter(Boolean).join(" ");
    return `${money(amount, currency)}${state}. ${parts}`;
  }
  const month = selected !== null && history[selected] ? read(selected) : null;
  const change: Told | null =
    month?.change ??
    // One day of a month that was asked for still says how it differs from the day before.
    (drawnFrom && (shape !== "none" || (interval === "day" && !recent))
      ? periodChange(drawnFrom, estimate, history, names)
      : null);
  const first = !cash && trackedSince(drawnFrom?.history ?? []);
  const since =
    shape === "none" && first && first.day !== report?.day && first.day;

  return (
    <div className="scene">
      <div className={tile} data-history={report && shape}>
        {report && <Sky />}
        <div className={`${head} ${skySpace} @container`}>
          <h2 className="font-semibold max-sm:min-h-12 max-sm:pr-[min(7rem,40%)] sm:text-lg">
            {report ? nameOf(report, single) : "Net worth"}
          </h2>
          <SceneAmount
            amount={
              report &&
              (single && isDebt(single.kind)
                ? (report.net_worth?.replace(/^-/, "") ?? null)
                : report.net_worth)
            }
          />
          {!report && (
            // As tall as the words of a full year, so that the hills stay in place.
            <p
              className="mt-2 min-h-22 sm:min-h-14 sm:text-lg"
              role={announce ? "status" : undefined}
            >
              Loading net worth…
            </p>
          )}
          {report && (
            // The words for a month can take a line more, and the hills must not move.
            <div className={shape === "none" ? "" : "max-sm:min-h-24"}>
              {(shape !== "none" || change) && (
                <p
                  data-part="change"
                  className="figure mt-2 min-h-[1lh] text-sm sm:text-base"
                >
                  {month && (
                    <span data-part="picked">
                      {months[selected!].name}
                      {month.state}:{" "}
                      <strong>{money(month.amount, currency)}</strong>{" "}
                    </span>
                  )}
                  {change?.value && (
                    <>
                      <strong>{change.value}</strong>{" "}
                    </>
                  )}
                  {change?.note}
                  {change?.unseen && (
                    <span className="sr-only">{change.unseen}</span>
                  )}
                </p>
              )}
              {/* On phones the words for a month take its place. */}
              <div className={month ? "max-sm:hidden" : ""}>
                <About report={report} only={single} />
              </div>
            </div>
          )}
          {report && since && (
            <p className="text-sm leading-6">
              Tracking{" "}
              {report.coverage.total === 1 ? "this balance" : "balances"} since{" "}
              {shortDate(since, report.day)}
            </p>
          )}
          {report && report.net_worth === null && (
            <p className="text-sm leading-6">No USD balance is known yet.</p>
          )}
          {missing?.(estimate)}
        </div>
        {shape !== "none" && (
          <div className={`relative flex-1 ${heights[tall ? "full" : shape]}`}>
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
          </div>
        )}
        {!report && (
          <div className={`relative flex-1 ${heights.full}`}>
            <Ground />
          </div>
        )}
      </div>
      <div className="mt-3 flex flex-wrap content-start items-start gap-x-8 text-sm leading-6 text-muted *:open:basis-full empty:hidden sm:px-2">
        {drawnFrom && (
          <>
            {shape !== "none" && ((scale && scale.low !== 0) || estimate) && (
              <p className="basis-full">
                {[
                  scale &&
                    scale.low !== 0 &&
                    `The hills start at ${axisFormatter([scale.low, scale.high], currency, "en-US")(scale.low)}, not zero.`,
                  estimate && "The dashed line is an estimate.",
                ]
                  .filter(Boolean)
                  .join(" ")}
              </p>
            )}
            {hasCash && (
              <button
                type="button"
                aria-pressed={cash}
                onClick={() => setCash(!cash)}
                className="min-h-11 rounded-full border border-muted px-4 font-semibold text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-pressed:border-ink aria-pressed:bg-ink aria-pressed:text-white"
              >
                Cash minus cards
              </button>
            )}
            {children?.(estimate)}
            {shape !== "none" && view && (
              <ChartTable
                view={{
                  ...view,
                  rows: view.rows.map((row, index) =>
                    history[index].period === openMonth(drawnFrom)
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
            {shape !== "none" && (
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
