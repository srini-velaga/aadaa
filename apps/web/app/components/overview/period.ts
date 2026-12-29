import type { components } from "@finance/api-client";
import type { TransactionFilters } from "../transactions/transactions.types";
import { EMPTY_TRANSACTION_FILTERS } from "../transactions/transactions.filters";
import { transactionUrl } from "../../(shell)/transactions/filters";
import { formatTransactionDate as date } from "../transactions/transactions.format";

type CashFlow = components["schemas"]["CashFlow"];
type Covered = Pick<CashFlow, "months" | "as_of">;

/** What Overview can show. Each one ends with the latest data, not with today. */
export const PERIODS = [
  { name: "1M", words: "latest month", months: 1 },
  { name: "3M", words: "latest 3 months", months: 3 },
  { name: "YTD", words: "year to date", months: null },
  { name: "1Y", words: "latest 12 months", months: 12 },
] as const;

export type Period = (typeof PERIODS)[number];

/** What the API sends when it is asked for no range. */
export const YEAR: Period = PERIODS[3];

/** For the API, which ends both with the latest data. */
export interface CashFlowRange {
  /** YYYY-MM */
  start: string;
}

export interface OverviewRange {
  /** YYYY-MM-DD */
  start: string;
  interval?: "day";
}

/** Both as YYYY-MM. */
function addMonths(month: string, count: number): string {
  const day = new Date(month + "-01");
  day.setUTCMonth(day.getUTCMonth() + count);
  return day.toISOString().slice(0, 7);
}

export function thisMonth(): string {
  return new Date().toISOString().slice(0, 7);
}

/** The first month of a period, from its last one. */
export function firstMonth({ months }: Period, last: string): string {
  return months === null
    ? last.slice(0, 4) + "-01"
    : addMonths(last, 1 - months);
}

/**
 * What to ask net worth for, from its latest day with a balance and the latest month with
 * transactions. It ends with that day, so where the two are more than a month apart it
 * counts back from its own month. Otherwise it starts with cash flow, also when the
 * balances are already from the month after.
 */
export function overviewRange(
  period: Period,
  day: string,
  month?: string,
): OverviewRange {
  const own = day.slice(0, 7);
  const last = month === addMonths(own, -1) ? month : own;
  return {
    start: firstMonth(period, last) + "-01",
    ...(period.months === 1 && { interval: "day" }),
  };
}

/** The range of one month, for the API. */
export function monthRange(period: string) {
  return { start: period, end: addMonths(period, 1) };
}

/** Cash flow always returns a contiguous range, including unknown months. */
export function range(months: CashFlow["months"]) {
  const last = new Date(months[months.length - 1].period + "-01");
  last.setUTCMonth(last.getUTCMonth() + 1, 0);
  return {
    dateFrom: months[0].period + "-01",
    dateTo: last.toISOString().slice(0, 10),
  };
}

/** The last month, if it was not over when the report was read. */
export function unfinishedMonth({ months, as_of }: Covered): string | null {
  const { period } = months[months.length - 1];
  return as_of.slice(0, 7) <= period ? period : null;
}

const monthName = new Intl.DateTimeFormat("en-US", {
  month: "long",
  timeZone: "UTC",
});

export function coveredDates(report: Covered): string {
  const { dateFrom, dateTo } = range(report.months);
  const day = report.as_of.slice(0, 10);
  // A report can also be read before its month, for a date in the future.
  const until = dateFrom <= day && day < dateTo ? day : dateTo;
  return `${date(dateFrom)} to ${date(until)}`;
}

/** The dates, and that the last month still changes. */
export function coveredPeriod(report: Covered): string {
  const unfinished = unfinishedMonth(report);
  return unfinished
    ? `${coveredDates(report)}. ${monthName.format(new Date(unfinished + "-01"))} is not over.`
    : coveredDates(report);
}

export type OpenTransactions = (filters: TransactionFilters) => void;

/**
 * A link to the transactions behind a figure. Browsers and servers record addresses, so
 * only the demo has the filters there. Where people sign in, `onOpen` hands them over. It
 * is not called for a new tab, which then shows every transaction.
 */
export function linkTo(
  months: CashFlow["months"],
  onOpen?: OpenTransactions,
  categoryId = "",
) {
  return ledgerLink(range(months), onOpen, categoryId);
}

export function ledgerLink(
  dates: ReturnType<typeof range>,
  onOpen?: OpenTransactions,
  categoryId = "",
) {
  const filters = {
    ...EMPTY_TRANSACTION_FILTERS,
    ...dates,
    categoryId,
  };
  return onOpen
    ? { href: "/transactions", onNavigate: () => onOpen(filters) }
    : { href: transactionUrl(filters) };
}
