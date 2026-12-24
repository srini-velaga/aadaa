import { gridOpacity, palette } from "../../palette";
import type {
  BarSeriesOption,
  LineSeriesOption,
  GridComponentOption,
  LegendComponentOption,
  MarkAreaComponentOption,
  TooltipComponentOption,
} from "echarts";
import type { ComposeOption } from "echarts/core";
import {
  AXIS_STEPS,
  axisFormatter,
  coverageOfAccount,
  formatBarAmount,
  formatExactAmount,
  formatExactQuantity,
  isSupportedCurrency,
  rankByAmount,
  sharesOfTotal,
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
  ChartItem,
  NetWorthData,
} from "./charts.types";

export type ChartOption = ComposeOption<
  | BarSeriesOption
  | LineSeriesOption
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
  layout: "time" | "ranked";
  height: number;
  option: ChartOption;
}

const TEXT = { color: palette.muted, fontFamily: "Arial, sans-serif" };
const TOOLTIP = {
  trigger: "axis",
  confine: true,
  backgroundColor: palette.white,
  textStyle: { color: palette.ink },
} as const;

const TIME_CHART_HEIGHT = 300;
const RANKED_ROW_HEIGHT = 40;
/** Longer amounts are rounded on the bar. The tooltip and table stay exact. */
const LONGEST_BAR_LABEL = 12;
const MAX_LISTED_RUNS = 4;

function joinList(parts: readonly string[], locale: string): string {
  return new Intl.ListFormat(locale, { type: "conjunction" }).format(parts);
}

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
  return joinList(parts, locale);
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

function shading(
  gaps: readonly [number, number][],
  axis: "xAxis" | "yAxis",
  label?: string,
) {
  return {
    silent: true,
    itemStyle: { color: palette.muted, opacity: 0.12 },
    label: label
      ? { ...TEXT, show: true, position: "insideLeft" as const }
      : { show: false },
    data: gaps.map(
      ([first, last]) =>
        [{ name: label, [axis]: first }, { [axis]: last }] as [object, object],
    ),
  };
}

interface TimeSeries {
  name: string;
  amounts: ChartAmount[];
}

interface TimeRows {
  /** Every row with a value is partial, so no single row stands out. */
  allPartial: boolean;
  labels: string[];
  rows: ChartRow[];
  plotted: (number | null)[][];
  gaps: [number, number][];
  statements: string[];
}

function buildTimeRows(
  periods: string[],
  interval: PeriodInterval,
  series: TimeSeries[],
  partial: (boolean | undefined)[],
  currency: string,
  locale: string,
): TimeRows {
  const labels = periods.map(periodFormatter(interval, locale));
  const printed = series.map(({ amounts }) =>
    amounts.map((amount) => formatExactAmount(amount, currency, locale)),
  );
  const coverage = periods.map((_, index) =>
    coverageOf(
      printed.map((cells) => cells[index]),
      partial[index],
    ),
  );
  const plotted = series.map(({ amounts }) => amounts.map(toPlotNumber));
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
    allPartial,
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
  baseline: number[],
  currency: string,
  locale: string,
): ChartOption {
  const known = plotted.flat().filter((value) => value !== null);
  return {
    animation: false,
    textStyle: TEXT,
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
        lineStyle: { color: palette.muted, opacity: 1 },
      },
      axisLabel: { ...TEXT, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      splitNumber: AXIS_STEPS,
      splitLine: { lineStyle: { color: palette.muted, opacity: gridOpacity } },
      axisLabel: {
        ...TEXT,
        formatter: axisFormatter([...known, ...baseline], currency, locale),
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

/** Returns null when the periods or currency cannot be trusted. */
export function buildNetWorthView(
  data: NetWorthData,
  locale: string,
): ChartView | null {
  const sorted = sortedByPeriod(data.points, data.interval);
  if (!sorted || !isSupportedCurrency(data.currency)) return null;
  const { periods, entries } = sorted;
  const partial = entries.map((entry) => rowPartial(entry, data.coverage));
  const { allPartial, labels, rows, plotted, gaps, statements } = buildTimeRows(
    periods,
    data.interval,
    [
      {
        name: "Net worth",
        amounts: entries.map((entry) => entry?.amount ?? null),
      },
    ],
    partial,
    data.currency,
    locale,
  );
  const values = plotted[0];
  const base = timeOption(labels, plotted, [], data.currency, locale);
  const lastIndex = values.length - 1;

  return {
    rowHeading: data.interval === "day" ? "Date" : "Month",
    columns: ["Net worth", "Coverage"],
    rows,
    plotted,
    gaps,
    statements,
    layout: "time",
    height: TIME_CHART_HEIGHT,
    option: {
      ...base,
      yAxis: { ...base.yAxis, scale: true } as ChartOption["yAxis"],
      series: [
        {
          type: "line",
          name: "Net worth",
          connectNulls: false,
          showAllSymbol: true,
          symbolSize: 8,
          color: palette["series-primary"],
          lineStyle: { width: 2, cap: "round", join: "round" },
          data: values.map((value, index) => {
            const hollow = partial[index] === true;
            // A point between two gaps has no line, so it needs a marker.
            const alone =
              (values[index - 1] ?? null) === null &&
              (values[index + 1] ?? null) === null;
            return {
              value: value ?? "-",
              symbol:
                value !== null &&
                ((hollow && !allPartial) || alone || index === lastIndex)
                  ? "circle"
                  : "none",
              itemStyle: hollow
                ? {
                    color: palette.white,
                    borderColor: palette["series-primary"],
                    borderWidth: 2,
                  }
                : { color: palette["series-primary"] },
            };
          }),
        },
        // ECharts shades whole periods for bars but only point to point for
        // lines. An empty bar series keeps known neighbours unshaded.
        {
          type: "bar",
          silent: true,
          data: values.map(() => "-"),
          markArea: shading(gaps, "xAxis"),
        },
      ],
    },
  };
}

/** Returns null when the periods or currency cannot be trusted. */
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
      {
        name: "Income",
        amounts: entries.map((entry) => entry?.income ?? null),
      },
      {
        name: "Spending",
        amounts: entries.map((entry) => entry?.spending ?? null),
      },
      { name: "Net", amounts: entries.map((entry) => entry?.net ?? null) },
    ],
    entries.map((entry) => rowPartial(entry, data.coverage)),
    data.currency,
    locale,
  );
  const [income, spending, net] = plotted.map((values) =>
    values.map((value) => value ?? "-"),
  );
  const base = timeOption(labels, plotted, [0], data.currency, locale);
  const bar = { type: "bar", barMaxWidth: 24, barGap: "10%" } as const;

  return {
    rowHeading: "Month",
    columns: ["Income", "Spending", "Net", "Coverage"],
    rows,
    plotted,
    gaps,
    statements,
    layout: "time",
    height: TIME_CHART_HEIGHT,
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
        textStyle: TEXT,
      },
      tooltip: { ...base.tooltip, axisPointer: { type: "shadow" } },
      series: [
        {
          ...bar,
          name: "Income",
          color: palette["series-primary"],
          data: income,
          markArea: shading(gaps, "xAxis"),
        },
        {
          ...bar,
          name: "Spending",
          color: palette["series-secondary"],
          data: spending,
        },
        {
          type: "line",
          name: "Net",
          connectNulls: false,
          showAllSymbol: true,
          symbol: "circle",
          symbolSize: 8,
          color: palette.ink,
          lineStyle: { width: 2 },
          data: net,
        },
      ],
    },
  };
}

/** Horizontal bars, largest first. Returns null for an unknown currency. */
export function buildRankedView(
  data: {
    currency: string;
    items: readonly (ChartItem & { quantity?: string })[];
    /** Allocation only. The value the brokerage reported. */
    accountValue?: ChartAmount;
  },
  kind: "spending" | "allocation",
  locale: string,
): ChartView | null {
  if (!isSupportedCurrency(data.currency)) return null;
  const items = rankByAmount(data.items);
  const amounts = items.map(({ amount }) => amount);
  const printed = amounts.map((amount) =>
    formatExactAmount(amount, data.currency, locale),
  );
  const names = items.map(({ name }) => name);
  const values = amounts.map(toPlotNumber);
  const gaps = findRuns(values.map((value) => value === null));
  const shares = kind === "allocation" ? sharesOfTotal(amounts, locale) : null;

  const statements: string[] = [];
  if (kind === "allocation") {
    const covered = coverageOfAccount(
      amounts,
      data.accountValue ?? null,
      locale,
    );
    statements.push(
      covered
        ? `Valued holdings cover ${covered} of the reported account value.`
        : "How much of the account these holdings cover is unknown.",
    );
  }
  const quantities = items.map(({ quantity }) =>
    formatExactQuantity(quantity, locale),
  );
  const showQuantity = quantities.some((quantity) => quantity !== null);
  const missing = names
    .map((name, index) =>
      quantities[index] ? `${name} (quantity ${quantities[index]})` : name,
    )
    .filter((_, index) => printed[index] === null);
  if (missing.length > 0) {
    const listed = missing.slice(0, MAX_LISTED_RUNS);
    const rest = missing.length - listed.length;
    if (rest > 0) listed.push(`${rest} more`);
    statements.push(`No value for ${joinList(listed, locale)}.`);
  }
  if (kind === "allocation" && missing.length < items.length) {
    if (!shares) {
      statements.push(
        "Shares are left out because the known values do not add up to more than zero.",
      );
    } else if (missing.length > 0) {
      statements.push("Shares are of the known values only.");
    }
  }

  const barLabels = amounts.map(
    (amount, index) =>
      shares?.[index] ??
      formatBarAmount(amount, data.currency, locale, LONGEST_BAR_LABEL),
  );
  const longest = Math.max(0, ...barLabels.map((label) => label.length));

  return {
    rowHeading: kind === "spending" ? "Category" : "Holding",
    columns: [
      ...(showQuantity ? ["Quantity"] : []),
      kind === "spending" ? "Amount" : "Value",
      ...(shares ? ["Share"] : []),
    ],
    rows: items.map((item, index) => ({
      key: item.id,
      label: item.name,
      cells: [
        // Cash has no quantity.
        ...(showQuantity ? [quantities[index] ?? "–"] : []),
        printed[index] ?? UNAVAILABLE,
        ...(shares ? [shares[index] ?? UNAVAILABLE] : []),
      ],
    })),
    plotted: [values],
    gaps,
    statements,
    layout: "ranked",
    height: items.length * RANKED_ROW_HEIGHT + 16,
    option: {
      animation: false,
      textStyle: TEXT,
      grid: { left: 116, right: 16 + longest * 7, top: 8, bottom: 8 },
      xAxis: { type: "value", show: false },
      yAxis: {
        type: "category",
        inverse: true,
        data: names,
        axisTick: { show: false },
        axisLine: { onZero: false, show: false },
        axisLabel: {
          ...TEXT,
          color: palette.ink,
          interval: 0,
          width: 104,
          height: 28,
          lineHeight: 14,
          overflow: "break",
          lineOverflow: "truncate",
          ellipsis: "…",
        },
      },
      tooltip: {
        ...TOOLTIP,
        axisPointer: { type: "shadow" },
      },
      series: {
        type: "bar",
        barMaxWidth: 20,
        color: palette["series-primary"],
        data: values.map((value, index) => ({
          value: value ?? "-",
          itemStyle: {
            borderRadius:
              value !== null && value < 0 ? [4, 0, 0, 4] : [0, 4, 4, 0],
          },
          label: {
            show: value !== null && barLabels[index] !== "",
            position: "right" as const,
            color: palette.ink,
            formatter: () => barLabels[index],
          },
        })),
        markArea: shading(gaps, "yAxis", UNAVAILABLE),
      },
    },
  };
}
