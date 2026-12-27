import { gridOpacity, palette } from "../../palette";
import type {
  BarSeriesOption,
  GridComponentOption,
  LegendComponentOption,
  MarkAreaComponentOption,
  TooltipComponentOption,
} from "echarts";
import type { ComposeOption } from "echarts/core";
import {
  AXIS_STEPS,
  axisFormatter,
  formatExactAmount,
  isSupportedCurrency,
  toPlotNumber,
  UNAVAILABLE,
} from "./charts-format";
import {
  fillPeriods,
  findRuns,
  periodFormatter,
  type PeriodInterval,
} from "./charts-periods";
import type {
  CashFlowData,
  ChartAmount,
  ChartCoverage,
  NetWorthData,
} from "./charts.types";

export type ChartOption = ComposeOption<
  | BarSeriesOption
  | GridComponentOption
  | LegendComponentOption
  | MarkAreaComponentOption
  | TooltipComponentOption
>;

export interface ChartRow {
  key: string;
  label: string;
  /** One printed value per column. These strings come from the source decimals. */
  cells: string[];
}

/** Everything one chart shows, drawn and as text, from a single source. */
export interface ChartView {
  /** Heading for the row labels, then one heading per cell. */
  rowHeading: string;
  columns: string[];
  rows: ChartRow[];
  /** Lossy numbers used for drawing, one list per series. */
  plotted: (number | null)[][];
  /** First and last row index of each shaded run with a missing value. */
  gaps: [number, number][];
  /** Sentences about missing and partial values, shown above the chart. */
  statements: string[];
  height: number;
  option: ChartOption;
}

export const TEXT = { color: palette.muted };
/** Cash flow is drawn on the ink tile. */
const TEXT_ON_INK = { color: palette["on-ink-muted"] };
const TOOLTIP = {
  trigger: "axis",
  confine: true,
  backgroundColor: palette.white,
  textStyle: { color: palette.ink },
} as const;

const CASH_FLOW_HEIGHT = 260;
const MAX_LISTED_RUNS = 4;

function describeRuns(
  flags: readonly boolean[],
  labels: readonly string[],
  locale: string,
): string | null {
  const runs = findRuns(flags);
  if (runs.length === 0) return null;
  const parts = runs
    .slice(0, MAX_LISTED_RUNS)
    .map(([first, last]) =>
      first === last ? labels[first] : `${labels[first]} to ${labels[last]}`,
    );
  const rest = runs.length - parts.length;
  if (rest > 0) parts.push(`${rest} more`);
  return new Intl.ListFormat(locale, { type: "conjunction" }).format(parts);
}

type Coverage = "Complete" | "Partial" | "Not stated" | "No data";

/** A row without its own flag takes the coverage of the whole chart. */
function rowPartial(
  entry: { partial?: boolean } | undefined,
  coverage: ChartCoverage | undefined,
): boolean | undefined {
  if (entry?.partial !== undefined) return entry.partial;
  return coverage ? coverage.included < coverage.total : undefined;
}

function coverageOf(
  cells: readonly (string | null)[],
  partial: boolean | undefined,
): Coverage {
  if (cells.every((cell) => cell === null)) return "No data";
  if (partial || cells.includes(null)) return "Partial";
  // Only claim completeness when the source did.
  return partial === false ? "Complete" : "Not stated";
}

interface TimeRows {
  labels: string[];
  rows: ChartRow[];
  plotted: (number | null)[][];
  gaps: [number, number][];
  statements: string[];
}

function buildTimeRows(
  periods: string[],
  interval: PeriodInterval,
  series: ChartAmount[][],
  partial: (boolean | undefined)[],
  currency: string,
  locale: string,
): TimeRows {
  const labels = periods.map(periodFormatter(interval, locale));
  const printed = series.map((amounts) =>
    amounts.map((amount) => formatExactAmount(amount, currency, locale)),
  );
  const coverage = periods.map((_, index) =>
    coverageOf(
      printed.map((cells) => cells[index]),
      partial[index],
    ),
  );
  const plotted = series.map((amounts) => amounts.map(toPlotNumber));
  const gaps = findRuns(
    periods.map((_, index) => plotted.some((values) => values[index] === null)),
  );

  const known = coverage.filter((value) => value !== "No data");
  const allPartial =
    known.length > 1 && known.every((value) => value === "Partial");

  const statements: string[] = [];
  const missing = describeRuns(
    coverage.map((value) => value === "No data"),
    labels,
    locale,
  );
  const incomplete = describeRuns(
    coverage.map((value) => value === "Partial"),
    labels,
    locale,
  );
  if (missing) statements.push(`No data for ${missing}.`);
  if (allPartial) statements.push("Every figure shown is partial.");
  else if (incomplete) statements.push(`Partial figures for ${incomplete}.`);
  if (gaps.length > 0) {
    statements.push("Shaded gaps are unknown values, not zero.");
  }

  return {
    labels,
    rows: periods.map((period, index) => ({
      key: period,
      label: labels[index],
      cells: [
        ...printed.map((cells) => cells[index] ?? UNAVAILABLE),
        coverage[index],
      ],
    })),
    plotted,
    gaps,
    statements,
  };
}

function timeOption(
  labels: string[],
  plotted: (number | null)[][],
  currency: string,
  locale: string,
): ChartOption {
  const known = plotted.flat().filter((value) => value !== null);
  return {
    animation: false,
    grid: {
      left: 4,
      right: 16,
      top: 16,
      bottom: 4,
      outerBoundsMode: "same",
      outerBoundsContain: "axisLabel",
    },
    xAxis: {
      type: "category",
      data: labels,
      // Shading snaps to ticks, so keep one per period even when labels thin.
      axisTick: { show: false, interval: 0 },
      axisLine: {
        onZero: false,
        lineStyle: { color: TEXT_ON_INK.color, opacity: 1 },
      },
      axisLabel: { ...TEXT_ON_INK, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      splitNumber: AXIS_STEPS,
      splitLine: {
        lineStyle: { color: TEXT_ON_INK.color, opacity: gridOpacity },
      },
      axisLabel: {
        ...TEXT_ON_INK,
        formatter: axisFormatter([...known, 0], currency, locale),
      },
    },
    tooltip: TOOLTIP,
  };
}

function sortedByPeriod<Entry extends { period: string }>(
  entries: readonly Entry[],
  interval: PeriodInterval,
): { periods: string[]; entries: (Entry | undefined)[] } | null {
  const periods = fillPeriods(
    entries.map((entry) => entry.period),
    interval,
  );
  if (!periods) return null;
  const byPeriod = new Map(entries.map((entry) => [entry.period, entry]));
  return { periods, entries: periods.map((period) => byPeriod.get(period)) };
}

/**
 * The table and gaps of the net worth hills, which draw themselves. Returns null when
 * the periods or currency cannot be trusted.
 */
export function readNetWorth(
  data: NetWorthData,
  locale: string,
  name = "Net worth",
) {
  const sorted = sortedByPeriod(data.points, data.interval);
  if (!sorted || !isSupportedCurrency(data.currency)) return null;
  const { periods, entries } = sorted;
  const { labels, rows, statements, ...drawn } = buildTimeRows(
    periods,
    data.interval,
    [entries.map((entry) => entry?.amount ?? null)],
    entries.map((entry) => rowPartial(entry, undefined)),
    data.currency,
    locale,
  );
  const estimated = entries.map(
    (entry) => entry?.estimated === true && entry.amount !== null,
  );
  const runs = describeRuns(estimated, labels, locale);
  return {
    ...drawn,
    labels,
    rowHeading: data.interval === "day" ? "Date" : "Month",
    columns: [name, "Coverage"],
    rows: rows.map((row, index) => {
      const [amount, coverage] = row.cells;
      const partial = coverage === "Partial" ? ", partial" : "";
      return estimated[index]
        ? { ...row, cells: [amount, `Estimated${partial}`] }
        : row;
    }),
    statements: runs
      ? [`Estimated figures for ${runs}.`, ...statements]
      : statements,
  };
}

/**
 * Drawn on ink. The bars leave out net, which the tooltip and table have. Returns null
 * when the periods or currency cannot be trusted.
 */
export function buildCashFlowView(
  data: CashFlowData,
  locale: string,
): ChartView | null {
  const sorted = sortedByPeriod(data.months, "month");
  if (!sorted || !isSupportedCurrency(data.currency)) return null;
  const { periods, entries } = sorted;
  const { labels, rows, plotted, gaps, statements } = buildTimeRows(
    periods,
    "month",
    [
      entries.map((entry) => entry?.income ?? null),
      entries.map((entry) => entry?.spending ?? null),
      entries.map((entry) => entry?.net ?? null),
    ],
    entries.map((entry) => rowPartial(entry, data.coverage)),
    data.currency,
    locale,
  );
  const [income, spending] = plotted.map((values) =>
    values.map((value) => value ?? "-"),
  );
  const base = timeOption(labels, plotted, data.currency, locale);
  const open = periods.indexOf(data.unfinished ?? "");
  const bar = {
    type: "bar",
    barMaxWidth: 24,
    barGap: "10%",
    itemStyle: { borderRadius: 3 },
  } as const;

  return {
    rowHeading: "Month",
    columns: ["Income", "Spending", "Net", "Coverage"],
    rows: rows.map((row, index) =>
      index === open ? { ...row, label: `${row.label} so far` } : row,
    ),
    plotted,
    gaps,
    statements:
      open < 0 || periods.length === 1
        ? statements
        : [
            `${labels[open]} is not over, so it does not compare with a full month.`,
            ...statements,
          ],
    height: CASH_FLOW_HEIGHT,
    option: {
      ...base,
      grid: { ...base.grid, top: 44 },
      legend: {
        top: 0,
        left: 0,
        itemWidth: 14,
        itemHeight: 10,
        // The table always lists every series, so the chart does too.
        selectedMode: false,
        textStyle: TEXT_ON_INK,
      },
      tooltip: { ...base.tooltip, axisPointer: { type: "shadow" } },
      series: [
        {
          ...bar,
          name: "Income",
          color: palette.mint,
          data: income,
          markArea: {
            silent: true,
            itemStyle: { color: palette["on-ink-muted"], opacity: 0.24 },
            label: { show: false },
            data: gaps.map(([first, last]) => [
              { xAxis: first },
              { xAxis: last },
            ]),
          },
        },
        {
          ...bar,
          name: "Spending",
          color: palette["on-ink-spending"],
          data: spending,
        },
      ],
    },
  };
}
