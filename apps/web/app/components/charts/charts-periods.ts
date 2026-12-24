export type PeriodInterval = "day" | "month";

/** About 27 years of days. A wider range means a bad date, not real history. */
const MAX_PERIODS = 10_000;

const PATTERNS: Record<PeriodInterval, RegExp> = {
  day: /^\d{4}-\d{2}-\d{2}$/,
  month: /^\d{4}-\d{2}$/,
};

const KEY_LENGTH: Record<PeriodInterval, number> = { day: 10, month: 7 };

function parsePeriod(period: string, interval: PeriodInterval): Date | null {
  if (!PATTERNS[interval].test(period)) return null;
  const date = new Date(interval === "day" ? period : `${period}-01`);
  // Rejects dates such as 2026-02-30, which some engines roll forward.
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(period)
    ? date
    : null;
}

/**
 * Returns every period from the first to the last in order, including those
 * absent from the input. Returns null for duplicate or invalid periods.
 */
export function fillPeriods(
  periods: readonly string[],
  interval: PeriodInterval,
): string[] | null {
  if (periods.length === 0) return [];
  if (new Set(periods).size !== periods.length) return null;
  if (periods.some((period) => !parsePeriod(period, interval))) return null;

  const sorted = [...periods].sort();
  const last = sorted[sorted.length - 1];
  const cursor = parsePeriod(sorted[0], interval)!;
  const filled: string[] = [];
  while (filled.length < MAX_PERIODS) {
    const key = cursor.toISOString().slice(0, KEY_LENGTH[interval]);
    filled.push(key);
    if (key === last) return filled;
    if (interval === "day") cursor.setUTCDate(cursor.getUTCDate() + 1);
    else cursor.setUTCMonth(cursor.getUTCMonth() + 1);
  }
  return null;
}

/** Dates are calendar labels, so they are always read and printed in UTC. */
export function periodFormatter(
  interval: PeriodInterval,
  locale: string,
): (period: string) => string {
  const formatter = new Intl.DateTimeFormat(locale, {
    year: "numeric",
    month: "short",
    ...(interval === "day" ? { day: "numeric" } : {}),
    timeZone: "UTC",
  });
  return (period) =>
    formatter.format(new Date(interval === "day" ? period : `${period}-01`));
}

/** First and last index of each consecutive run of true values. */
export function findRuns(flags: readonly boolean[]): [number, number][] {
  const runs: [number, number][] = [];
  flags.forEach((flag, index) => {
    if (!flag) return;
    const current = runs[runs.length - 1];
    if (current && current[1] === index - 1) current[1] = index;
    else runs.push([index, index]);
  });
  return runs;
}
