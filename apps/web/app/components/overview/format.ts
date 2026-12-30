import {
  formatExactAmount,
  roundAmount,
  UNAVAILABLE,
} from "../charts/charts-format";
import { amountDirection } from "../transactions/transactions.format";

/** With every digit, for a single row that must match its source. */
export const exactMoney = (amount: string | null, currency = "USD") =>
  formatExactAmount(amount, currency, "en-US") ?? UNAVAILABLE;

/** In whole cents, because one brokerage account with more digits adds them to every total. */
export const money = (amount: string | null, currency = "USD") =>
  exactMoney(amount && roundAmount(amount, currency), currency);

export function signed(value: string, label = value) {
  const direction = amountDirection(value);
  if (direction === "none") return label.replace(/^-/, "");
  return direction === "in" ? "+" + label : label;
}

const day = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
    ...options,
  });
const [inYear, withYear] = [day({}), day({ year: "numeric" })];

/** A date beside another one, which says the year unless it is the same. */
export function shortDate(date: string, beside: string) {
  const format = date.slice(0, 4) === beside.slice(0, 4) ? inYear : withYear;
  return format.format(new Date(date + "T00:00:00Z"));
}

/** Today in this browser, as YYYY-MM-DD. */
export const localToday = () => new Date().toLocaleDateString("sv-SE");

/** "Today", "Yesterday" or the date. */
export function dayName(date: string, today = localToday()) {
  if (date === today) return "Today";
  const before = new Date(today + "T00:00:00Z");
  before.setUTCDate(before.getUTCDate() - 1);
  if (date === before.toISOString().slice(0, 10)) return "Yesterday";
  return shortDate(date, today);
}
