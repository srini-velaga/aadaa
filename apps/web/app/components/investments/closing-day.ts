import { formatTransactionDate as date } from "../transactions/transactions.format";

/** The day in New York, which is the one that account values close on. */
export function closingDay(time: string) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(time));
}

/** “Dec 30, 2025”, or the first and last of several days. Null without any. */
export function dayRange(days: readonly string[]) {
  const sorted = days.toSorted();
  if (sorted.length === 0) return null;
  const [first, last] = [sorted[0], sorted[sorted.length - 1]];
  return first === last ? date(first) : `${date(first)} to ${date(last)}`;
}
