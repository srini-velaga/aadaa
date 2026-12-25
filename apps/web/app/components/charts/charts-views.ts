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
  AllocationData,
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
  layout: "time" | "ranked";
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
  itemStyle = { color: palette.muted as string, opacity: 0.12 },
) {
  return {
    silent: true,
    itemStyle,
    label: label
      ? { ...TEXT, show: true, position: "insideLeft" as const }
      : { show: false },
    data: gaps.map(
      ([first, last]) =>
        [{ name: label, [axis]: first }, { [axis]: last }] as [object, object],
    ),
  };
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
export function readNetWorth(data: NetWorthData, locale: string) {
  const sorted = sortedByPeriod(data.points, data.interval);
  if (!sorted || !isSupportedCurrency(data.currency)) return null;
  const { periods, entries } = sorted;
  return {
    rowHeading: data.interval === "day" ? "Date" : "Month",
    columns: ["Net worth", "Coverage"],
    ...buildTimeRows(
      periods,
      data.interval,
      [entries.map((entry) => entry?.amount ?? null)],
      entries.map((entry) => rowPartial(entry, undefined)),
      data.currency,
      locale,
    ),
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
  const bar = {
    type: "bar",
    barMaxWidth: 24,
    barGap: "10%",
    itemStyle: { borderRadius: 3 },
  } as const;

  return {
    rowHeading: "Month",
    columns: ["Income", "Spending", "Net", "Coverage"],
    rows,
    plotted,
    gaps,
    statements,
    layout: "time",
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
          markArea: shading(gaps, "xAxis", undefined, {
            color: palette["on-ink-muted"],
            opacity: 0.24,
          }),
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

/** Horizontal bars, largest first. Returns null for an unknown currency. */
export function buildAllocationView(
  data: AllocationData,
  locale: string,
): ChartView | null {
  if (!isSupportedCurrency(data.currency)) return null;
  const items = rankByAmount(data.holdings);
  const amounts = items.map(({ amount }) => amount);
  const printed = amounts.map((amount) =>
    formatExactAmount(amount, data.currency, locale),
  );
  const names = items.map(({ name }) => name);
  const values = amounts.map(toPlotNumber);
  const gaps = findRuns(values.map((value) => value === null));
  const shares = sharesOfTotal(amounts, locale);

  const statements: string[] = [];
  const covered = coverageOfAccount(amounts, data.accountValue, locale);
  statements.push(
    covered
      ? `Valued holdings cover ${covered} of the reported account value.`
      : "How much of the account these holdings cover is unknown.",
  );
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
  if (missing.length < items.length) {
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
    rowHeading: "Holding",
    columns: [
      ...(showQuantity ? ["Quantity"] : []),
      "Value",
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
