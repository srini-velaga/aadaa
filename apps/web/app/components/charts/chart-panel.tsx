"use client";

import { useId, useMemo, useState, type ReactNode } from "react";
import { formatTimestamp } from "../account-format";
import { ChartCanvas } from "./chart-canvas";
import { resolveLocale } from "./charts-format";
import type { ChartView } from "./charts-views";
import type { ChartCoverage, ChartProps } from "./charts.types";

const NOTICE_CLASS =
  "mt-4 text-sm leading-6 [overflow-wrap:anywhere] text-muted";

function coverageStatements(coverage: ChartCoverage | undefined): string[] {
  if (!coverage) return [];
  const { included, total, unit, notes = [] } = coverage;
  return [
    included === total
      ? `Covers all ${total} ${unit}.`
      : `Covers ${included} of ${total} ${unit}.`,
    ...notes,
  ];
}

export function ChartTable({
  view,
  title,
  currency,
  open,
  notes = [],
  className = "mt-4 border-t border-ink/10 pt-3",
}: {
  view: Pick<ChartView, "rowHeading" | "columns" | "rows">;
  title: string;
  currency: string;
  open: boolean;
  /** What is missing or partial, where nothing else on the page says so. */
  notes?: readonly string[];
  className?: string;
}) {
  return (
    <details open={open} className={className}>
      <summary
        aria-label={`View data for ${title}`}
        className="min-h-11 cursor-pointer rounded-md py-2.5 text-sm leading-6 font-semibold focus-visible:outline-2 focus-visible:outline-ink"
      >
        View data
      </summary>
      {notes.length > 0 && <p className="pb-2 text-sm">{notes.join(" ")}</p>}
      <div
        role="region"
        aria-label={`${title} table`}
        tabIndex={0}
        className="max-h-96 overflow-auto rounded-md focus-visible:outline-2 focus-visible:outline-ink"
      >
        <table className="w-full border-collapse text-left text-sm">
          <caption className="py-2 text-left text-muted">
            {title}, exact values in {currency.trim().toUpperCase()}
          </caption>
          <thead>
            <tr className="border-b border-muted">
              <th scope="col" className="py-2 pr-4 font-semibold">
                {view.rowHeading}
              </th>
              {view.columns.map((column) => (
                <th
                  key={column}
                  scope="col"
                  className="py-2 pr-4 text-right font-semibold"
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr key={row.key} className="border-b border-ink/10">
                <th scope="row" className="py-2 pr-4 font-normal">
                  {row.label}
                </th>
                {row.cells.map((cell, index) => (
                  <td
                    key={view.columns[index]}
                    className="py-2 pr-4 text-right whitespace-nowrap tabular-nums"
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/**
 * Shell for a chart: states, coverage, drawing and table. It has no card, and its
 * title is for screen readers, because the tile around it shows one.
 */
export function ChartPanel<
  Data extends { currency: string; asOf?: string; coverage?: ChartCoverage },
>({
  defaultTitle,
  buildView,
  ...props
}: ChartProps<Data> & {
  defaultTitle: string;
  /** Must be a stable function. Returns null for data it cannot trust. */
  buildView: (data: Data, locale: string) => ChartView | null;
}) {
  const id = useId();
  // Tied to one view, so new data gets another attempt at drawing.
  const [failedView, setFailedView] = useState<ChartView | null>(null);

  const title = props.title ?? defaultTitle;
  const locale = resolveLocale(props.locale);
  const Heading = props.headingLevel ?? "h3";
  const data = props.state === "ready" ? props.data : null;
  const view = useMemo(
    () => (data ? buildView(data, locale) : null),
    [data, locale, buildView],
  );

  function shell(children: ReactNode) {
    return (
      <article
        aria-labelledby={`${id}-title`}
        className={`w-full min-w-0 ${props.className ?? ""}`}
      >
        <Heading id={`${id}-title`} className="sr-only">
          {title}
        </Heading>
        {props.subtitle ? (
          <p className="mt-1 text-sm [overflow-wrap:anywhere] text-muted">
            {props.subtitle}
          </p>
        ) : null}
        {children}
      </article>
    );
  }

  if (props.state === "loading") {
    return shell(
      <div role="status" aria-busy="true" className="mt-4">
        <p className="text-sm text-muted">Loading chart…</p>
        <div
          aria-hidden="true"
          className="mt-3 h-64 rounded-xl bg-ink/10 motion-safe:animate-pulse"
        />
      </div>,
    );
  }

  if (props.state === "failed" || (data && !view)) {
    const failed = props.state === "failed" ? props : null;
    return shell(
      <>
        <p role="status" className={NOTICE_CLASS}>
          {failed
            ? (failed.message ?? "This chart could not be loaded.")
            : "This chart's data could not be read, so no figures are shown."}
        </p>
        {failed?.onRetry ? (
          <button
            type="button"
            onClick={failed.onRetry}
            className="mt-3 min-h-11 rounded-full border border-ink px-5 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            Try again
          </button>
        ) : null}
      </>,
    );
  }

  if (!data || !view || view.rows.length === 0) {
    return shell(
      <p className={NOTICE_CLASS}>
        {(props.state === "empty" && props.message) ||
          "No data yet. Figures appear here once there is something to show."}
      </p>,
    );
  }

  const drawingFailed = failedView === view;
  const statements = [...coverageStatements(data.coverage), ...view.statements];
  const asOf = data.asOf ? formatTimestamp(data.asOf, locale) : null;
  const drawable = view.plotted.some((values) =>
    values.some((value) => value !== null),
  );

  return shell(
    <>
      <div
        id={`${id}-coverage`}
        className="mt-2 space-y-1 text-sm leading-6 [overflow-wrap:anywhere] text-muted"
      >
        {statements.length > 0 ? <p>{statements.join(" ")}</p> : null}
        {asOf ? (
          <p>
            As of <time dateTime={asOf.dateTime}>{asOf.label}</time>
          </p>
        ) : null}
      </div>
      {drawable && !drawingFailed ? (
        <>
          <ChartCanvas
            view={view}
            label={`${title} chart`}
            describedBy={`${id}-coverage ${id}-hint`}
            onError={() => setFailedView(view)}
          />
          <p id={`${id}-hint`} className="sr-only">
            Point at the chart, or focus it and use the arrow keys, to read each
            value.
          </p>
        </>
      ) : (
        <p role="status" className={NOTICE_CLASS}>
          {drawable
            ? "The chart could not be drawn. The table has the same values."
            : "No values are available to draw."}
        </p>
      )}
      {drawable && !drawingFailed && <ChartHelp title={title} />}
      <ChartTable
        view={view}
        title={title}
        currency={data.currency}
        open={!drawable || drawingFailed}
      />
    </>,
  );
}

export function ChartHelp({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <details className="text-sm leading-6 text-muted">
      <summary
        aria-label={`Help with ${title}`}
        className="w-fit min-h-11 min-w-11 cursor-pointer rounded-md py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        Help
      </summary>
      <p className="max-w-prose pb-2">
        Point, tap or use the arrow keys to read each value. {children}
      </p>
    </details>
  );
}
