"use client";

import type { components } from "@finance/api-client";
import { useMemo, useState, type ReactNode } from "react";
import { ChartTable } from "../charts/chart-panel";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import { buildNetWorthView } from "../charts/charts-views";
import { Ground, HillsScene } from "../hills/hills-scene";
import { scaleOf } from "../hills/hills";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { money, signed } from "./format";

type Overview = components["schemas"]["Overview"];
type Change = components["schemas"]["PointChange"];

/**
 * 3 months is 4 figures, and the change is from the first of them. A year is all that the
 * API sent, and its change is from the day before.
 */
const RANGES = [
  { name: "3M", words: "3 months", figures: 4 },
  { name: "6M", words: "6 months", figures: 7 },
  { name: "1Y", words: "1 year", figures: Infinity },
];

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

function Amount({ amount }: { amount: string | null }) {
  const text = money(amount);
  const cents = text.lastIndexOf(".");
  // Long amounts are smaller, so that they stay on one line.
  const size =
    text.length > 14 ? "text-[min(7cqi,3.5rem)]" : "text-[min(14cqi,5.25rem)]";
  return (
    <span
      className={`figure ${size} leading-none font-extrabold tracking-tight tabular-nums`}
    >
      {cents < 0 ? text : text.slice(0, cents)}
      {cents >= 0 && <span className="text-[0.5em]">{text.slice(cents)}</span>}
    </span>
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

/** The change over a range, which only the API can tell. */
function rangeChange(report: Overview, from: number) {
  const point = report.history[from];
  const { since, change } =
    from === 0
      ? { since: report.change.since, change: report.change }
      : { since: point.day, change: point.change_to_end };
  const value = change && changeText(change);
  if (value) return { value, note: `since ${date(since)}` };
  const start = from === 0 ? report.change.baseline : point.amount;
  const end = report.history[report.history.length - 1]?.amount ?? null;
  const reason = !change
    ? ""
    : start === null
      ? ", which has no figure"
      : end === null
        ? report.net_worth === null
          ? ", as there is no figure now"
          : ", as the total is now partial"
        : ", when other accounts counted";
  return { value: "Change unavailable", note: `since ${date(since)}${reason}` };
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
  const [range, setRange] = useState(RANGES[2]);
  const [selected, setSelected] = useState<number | null>(null);
  const history = report?.history;
  const currency = report?.currency ?? "USD";
  const interval = report?.interval ?? "month";
  const view = useMemo(
    () =>
      history &&
      buildNetWorthView({ currency, interval, points: history }, "en-US"),
    [history, currency, interval],
  );
  const from = Math.max((history?.length ?? 0) - range.figures, 0);
  const months = useMemo(
    () =>
      (history ?? []).slice(from).map(({ amount }, index) => ({
        name: view?.rows[from + index].label ?? "",
        value: toPlotNumber(amount),
        amount: money(amount, currency),
      })),
    [history, view, from, currency],
  );
  const known = history?.some(({ amount }) => amount !== null);
  const drawn = view && known;
  const scale = scaleOf(months.map(({ value }) => value));

  function read(month: number) {
    const index = from + month;
    const { amount, partial } = report!.history[index];
    const total = isPartialTotal(report!, index);
    const names = view!.rows.map(({ label }) => label);
    return {
      amount: total ? report!.net_worth : amount,
      partial: total || (partial && amount !== null) ? " (partial)" : "",
      change: { value: "", ...monthChange(report!, names, index) },
    };
  }
  function describe(month: number) {
    const { amount, partial, change } = read(month);
    const parts = [change.value, change.note].filter(Boolean).join(" ");
    return `${money(amount, currency)}${partial}. ${parts}`;
  }
  const month = report && view && selected !== null ? read(selected) : null;
  const title = month
    ? `Net worth, ${months[selected!].name}${month.partial}`
    : "Net worth";
  const amount = month ? month.amount : (report?.net_worth ?? null);
  const change = month?.change ?? (report && rangeChange(report, from));

  return (
    <div className="scene">
      <div className={tile}>
        <div className={head + " @container"}>
          <h2 className="font-semibold sm:pr-48 sm:text-lg">{title}</h2>
          <p className="mt-1 flex min-h-[min(14cqi,5.25rem)] items-end">
            {report && <Amount amount={amount} />}
          </p>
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
              label="Net worth by month"
              months={months}
              currency={currency}
              selected={selected}
              onSelect={setSelected}
              describe={describe}
            />
          ) : (
            <Ground />
          )}
        </div>
        <div
          role="group"
          aria-label="Time range"
          className="-mt-px flex flex-wrap justify-center gap-1 bg-ink pb-3 sm:absolute sm:top-6 sm:right-8 sm:z-10 sm:bg-transparent sm:pb-0"
        >
          {RANGES.map((option) => (
            <button
              key={option.name}
              type="button"
              aria-pressed={option === range}
              onClick={() => {
                setRange(option);
                setSelected(null);
              }}
              className={`${drawn ? "" : "invisible"} min-h-11 min-w-13 rounded-full px-4 text-[0.9375rem] font-semibold text-white hover:bg-white/15 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white aria-pressed:bg-white aria-pressed:text-ink sm:text-ink sm:hover:bg-white/40 sm:focus-visible:outline-ink sm:aria-pressed:bg-ink sm:aria-pressed:text-white forced-colors:aria-pressed:outline-2`}
            >
              {option.name}
              <span className="sr-only"> ({option.words})</span>
            </button>
          ))}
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
                view={view}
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
