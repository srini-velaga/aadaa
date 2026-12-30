import type { components } from "@finance/api-client";
import {
  overviewRange,
  PERIODS,
  YEAR,
  type OverviewRange,
  type Period,
} from "./period";

type Schema = components["schemas"];
type Overview = Schema["Overview"];

/** With the days of a history that is too short to draw month by month. */
export type FittedOverview = Overview & { recent?: Overview };

/** Fewer points than this say more in words than as a landscape. */
const ENOUGH_MONTHS = 3;
const ENOUGH_DAYS = 14;

export type Shape = "none" | "short" | "full";

type Point = Pick<
  Schema["NetWorthPoint"],
  "amount" | "partial" | "change_to_end"
>;

const known = ({ amount }: Point) => amount !== null;

/** The points from the first known one on. A gap after that one stays a gap. */
export function withoutTheEmptyStart<T extends Point>(history: readonly T[]) {
  const first = history.findIndex(known);
  return first < 0 ? [] : history.slice(first);
}

/**
 * The first point from which on the same accounts are counted as at the end. An account
 * that came later would look like money earned.
 */
export function comparable<T extends Point>(history: readonly T[]) {
  if (history.at(-1)?.amount == null) return [];
  const first = history.findIndex(
    ({ change_to_end }) => change_to_end?.amount != null,
  );
  return first < 0 ? history.slice(-1) : history.slice(first);
}

/** The first day from which on every account that should count has had a balance. */
export function trackedSince<T extends Point>(history: readonly T[]) {
  const last = history.at(-1);
  if (!last || !known(last)) return;
  // One account is always missing, so only the same accounts say something.
  if (last.partial) return comparable(history)[0];
  const missing = history.findLastIndex(
    (point) => point.partial || !known(point),
  );
  return history[missing + 1];
}

const isFlat = (history: readonly Point[]) =>
  new Set(history.filter(known).map(({ amount }) => Number(amount))).size < 2;

/** How much room a history deserves. */
export function shapeOf(
  history: readonly Point[],
  interval: Overview["interval"],
  /** Of an account that is still new, not a month that was asked for. */
  recent: boolean,
): Shape {
  if (recent)
    return comparable(history).length < ENOUGH_DAYS ? "none" : "short";
  const points = history.filter(known).length;
  if (points < (interval === "day" ? 2 : ENOUGH_MONTHS)) return "none";
  return isFlat(history) ? "short" : "full";
}

/** Whether the whole history deserves all of the room. */
export function isTall(year: FittedOverview | null | undefined) {
  if (!year || year.recent) return false;
  const estimate = year.estimated_history;
  const shown = estimate?.covers === "net_worth" ? estimate : year;
  const history = withoutTheEmptyStart<Point>(shown.history);
  return shapeOf(history, year.interval, false) === "full";
}

/** Adds the days to a report that knows only a month or two. */
export async function fitHistory(
  request: Promise<Overview | null>,
  load: (range: OverviewRange) => Promise<Overview | null>,
): Promise<FittedOverview | null> {
  const report = await request;
  if (!report || report.interval === "day") return report;
  const { history, estimated_history: estimate } = report;
  const shown = estimate?.covers === "net_worth" ? estimate.history : history;
  const points = shown.filter(known);
  if (points.length === 0 || points.length >= ENOUGH_MONTHS) return report;
  const start = history.find(known)?.period;
  const recent =
    start &&
    (await load({ start: start + "-01", interval: "day" }).catch(() => null));
  // Two reads can be from either side of a change, and then only one of them counts.
  return recent && recent.net_worth === report.net_worth
    ? { ...report, recent }
    : report;
}

/**
 * The periods that the known history fills, and the shortest one that holds all of it.
 * One period alone is no choice.
 */
export function periodsFor(
  year: Overview | null | undefined,
  /** The latest one with transactions. */
  month?: string,
): Period[] {
  if (!year || year.interval === "day") return [];
  const estimate = year.estimated_history;
  const shown = estimate?.covers === "net_worth" ? estimate : year;
  const months = withoutTheEmptyStart(shown.history).length;
  if (months < ENOUGH_MONTHS) return [];
  // The first months that are offered already. In March the year to date is the latest
  // three months.
  const starts = new Set<string>();
  const offered = PERIODS.filter((period) => {
    if (period === YEAR) return true;
    const { start, interval } = overviewRange(period, year.day, month);
    const first = start.slice(0, 7);
    const length = shown.history.filter(
      (point) => point.period >= first,
    ).length;
    if (length >= months || starts.has(start)) return false;
    if (interval !== "day" && length < ENOUGH_MONTHS) return false;
    starts.add(start);
    return true;
  });
  return offered.length > 1 ? offered : [];
}
