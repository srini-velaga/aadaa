"use client";

import type { components } from "@finance/api-client";
import { useMemo, useState, type ReactNode } from "react";
import { ChartTable } from "../charts/chart-panel";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import { readNetWorth } from "../charts/charts-views";
import { Ground } from "../hills/ground";
import { HillsScene } from "../hills/hills-scene";
import { BESIDE_SUN, Sun } from "../hills/sun";
import { scaleOf } from "../hills/hills";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { money, signed } from "./format";
import { SceneAmount } from "./tile";

type Overview = components["schemas"]["Overview"];
type Change = components["schemas"]["PointChange"];

const tile =
  "relative flex min-h-[29.5rem] flex-col overflow-hidden rounded-[1.75rem] bg-mint sm:min-h-[34rem]";
const head = "relative z-10 p-5 pb-0 sm:p-8 sm:pb-0";

/** The tile without figures, for a failure or a first step in the same place. */
export function NetWorthFrame({ children }: { children: ReactNode }) {
  return (
    <div className={tile}>
      <div className={head + " max-w-xl"}>{children}</div>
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

/** The last month can have a partial total that the history leaves out. */
function isPartialTotal(report: Overview, index: number) {
  return (
    index === report.history.length - 1 &&
    report.history[index].amount === null &&
    report.net_worth !== null
  );
}

/** Both the words that show and the ones that a screen reader hears for a month. */
function monthChange(report: Overview, names: string[], index: number) {
  const { amount, change } = report.history[index];
  const { baseline, since } = report.change;
  const earlier = index === 0 ? date(since) : names[index - 1];
  const known = index === 0 ? baseline : report.history[index - 1].amount;
  if (isPartialTotal(report, index))
    return { note: "Not every account has a figure, so it is not drawn" };
  if (amount === null) return { note: `No data for ${names[index]}` };
  if (known === null) return { note: `No figure for ${earlier} to compare` };
  // An API from before RKI-127 does not send the change of each month.
  if (!change) return { note: "Change unavailable" };
  const value = changeText(change);
  return value
    ? { value, note: `from ${earlier}` }
    : { note: `Not compared with ${earlier}, when other accounts counted` };
}

/** The change over the period, which only the API can tell. */
function periodChange(report: Overview) {
  const { since, baseline } = report.change;
  const value = changeText(report.change);
  if (value) return { value, note: `since ${date(since)}` };
  const end = report.history[report.history.length - 1]?.amount ?? null;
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
  /** What the figure covers, below the tile. */
  children?: ReactNode;
}) {
  const [picked, setPicked] = useState<{ index: number; of?: Overview }>();
  // Another report has other months.
  const selected = picked && picked.of === report ? picked.index : null;
  const history = report?.history;
  const currency = report?.currency ?? "USD";
  const interval = report?.interval ?? "month";
  const view = useMemo(
    () =>
      history && readNetWorth({ currency, interval, points: history }, "en-US"),
    [history, currency, interval],
  );
  const months = useMemo(
    () =>
      (history ?? []).map(({ amount, period }, index) => ({
        name: view?.rows[index].label ?? "",
        short: interval === "day" ? String(+period.slice(-2)) : undefined,
        value: toPlotNumber(amount),
        amount: money(amount, currency),
      })),
    [history, view, interval, currency],
  );
  const known = history?.some(({ amount }) => amount !== null);
  const drawn = view && known;
  const scale = scaleOf(months.map(({ value }) => value));

  function read(index: number) {
    const { amount, partial, period } = report!.history[index];
    const total = isPartialTotal(report!, index);
    const names = view!.rows.map(({ label }) => label);
    return {
      amount: total ? report!.net_worth : amount,
      state:
        (period === openMonth(report!) ? " so far" : "") +
        (total || (partial && amount !== null) ? " (partial)" : ""),
      change: { value: "", ...monthChange(report!, names, index) },
    };
  }
  function describe(index: number) {
    const { amount, state, change } = read(index);
    const parts = [change.value, change.note].filter(Boolean).join(" ");
    return `${money(amount, currency)}${state}. ${parts}`;
  }
  const month = report && view && selected !== null ? read(selected) : null;
  const title = month
    ? `Net worth, ${months[selected!].name}${month.state}`
    : "Net worth";
  const amount = month ? month.amount : (report?.net_worth ?? null);
  const change = month?.change ?? (report && periodChange(report));

  return (
    <div className="scene">
      <div className={tile}>
        {drawn && <Sun />}
        <div className={`${head} ${BESIDE_SUN} @container`}>
          <h2 className="font-semibold sm:text-lg">{title}</h2>
          <SceneAmount amount={report && amount} />
          {change ? (
            <p className="figure mt-2 min-h-[2lh] sm:text-lg lg:min-h-lh">
              {change.value && (
                <>
                  <strong>{change.value}</strong>{" "}
                </>
              )}
              {change.note}
            </p>
          ) : (
            <p
              className="mt-2 min-h-[2lh] sm:text-lg lg:min-h-lh"
              role={announce ? "status" : undefined}
            >
              Loading net worth…
            </p>
          )}
        </div>
        <div className="relative mt-8 min-h-52 flex-1 sm:mt-6">
          {drawn ? (
            <HillsScene
              label={`Net worth by ${interval}`}
              unit={interval}
              months={months}
              currency={currency}
              selected={selected}
              onSelect={(index) =>
                setPicked(index === null ? undefined : { index, of: report })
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
            </p>
            {!known && report.net_worth === null && (
              <p className="basis-full">
                No net worth is known for this period yet. The hills appear once
                an account has a balance in USD.
              </p>
            )}
            {children}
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
                title="Net worth"
                currency={currency}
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
