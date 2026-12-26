import type { DateFormat, PositiveAmounts } from "./csv-import.types";

// The same rules as the API's, which has the last word. See ADR 0014.
const DATES: Record<DateFormat, RegExp> = {
  "YYYY-MM-DD": /^(?<y>\d{4})-(?<m>\d{2})-(?<d>\d{2})$/,
  "MM/DD/YYYY": /^(?<m>\d{1,2})\/(?<d>\d{1,2})\/(?<y>\d{4})$/,
  "MM/DD/YY": /^(?<m>\d{1,2})\/(?<d>\d{1,2})\/(?<y>\d{2})$/,
};
const FORMATS = Object.keys(DATES) as DateFormat[];
const AMOUNT =
  /^(?<sign>[-+]?)(?<dollar>\$?)(?<late>[-+]?)(?<whole>\d{1,3}(?:,\d{3})+|\d*)(?:\.(?<minor>\d+))?$/;
const DOLLARS = ["USD", "CAD", "AUD", "NZD", "HKD", "SGD", "MXN"];
const MINOR_DIGITS: Record<string, number> = { JPY: 0, KWD: 3 };

/** The day as YYYY-MM-DD, or null if it is not one that is written this way. */
export function readDate(text: string, format: DateFormat): string | null {
  const parts = DATES[format].exec(text)?.groups;
  if (!parts) return null;
  const year = parts.y.length === 2 ? `20${parts.y}` : parts.y;
  const day = `${year}-${parts.m.padStart(2, "0")}-${parts.d.padStart(2, "0")}`;
  const found = new Date(`${day}T00:00:00Z`);
  // A day such as February 30 turns into another one.
  return Number.isNaN(found.getTime()) || !found.toISOString().startsWith(day)
    ? null
    : day;
}

/** Whether the API takes this day: from 1900, and not after today anywhere on earth. */
export const isAccepted = (day: string) =>
  day >= "1900" &&
  day <= new Date(Date.now() + 14 * 60 * 60 * 1000).toISOString().slice(0, 10);

/** The one format that a date fits. No date fits two of them. */
export const formatOf = (text: string) =>
  FORMATS.find((format) => readDate(text, format)) ?? null;

export const isDate = (text: string) => formatOf(text) !== null;

// An amount such as 2,500.00 without quotes, which CSV reads as two values.
const CUT_OFF =
  /^\(?[-+\u2212]?\$?[-+\u2212]?\d{1,3}(?:,\d{3})+(?:\.\d|[^\w,]*(?:[A-Za-z]{2,3}[^\w,]*)?(?:,|$))/;

/** Whether an amount may go on in the next value, given all values from it on. */
export const isCutOff = (cells: readonly string[]) =>
  !cells[0]?.includes(",") && CUT_OFF.test(cells.join(","));

/** The number as it is signed in the file, also a zero, or null if it can't be used. */
function readNumber(text: string, currency: string): string | null {
  const plain = text.replaceAll("\u2212", "-");
  const bracketed = plain.startsWith("(") && plain.endsWith(")");
  const parts = AMOUNT.exec(bracketed ? plain.slice(1, -1) : plain)?.groups;
  if (!parts) return null;
  const { sign, late, dollar, minor = "" } = parts;
  const whole = parts.whole.replaceAll(",", "");
  const signs = [sign, late, bracketed ? "-" : ""].filter(Boolean);
  if (
    signs.length > 1 ||
    (dollar && !DOLLARS.includes(currency)) ||
    minor.length > (MINOR_DIGITS[currency] ?? 2) ||
    whole.length > 12 ||
    !(whole + minor)
  )
    return null;
  const isMinus = signs.includes("-") && /[1-9]/.test(whole + minor);
  return `${isMinus ? "-" : ""}${whole || "0"}${minor && `.${minor}`}`;
}

// An apostrophe that keeps a spreadsheet from running text as a formula.
const ESCAPED = /(^|[;\t\r\n][\s"]*)'(?=\s*[=+\-@\t\r\n＝＋－＠])/g;

/** The merchant as it is saved. */
export const readMerchant = (text: string) =>
  text.replace(ESCAPED, "$1").trim().replace(/\s+/g, " ");

const isZero = (amount: string) => !/[1-9]/.test(amount);

/** The exact amount with money in as positive, or null if it can't be used. */
export function readAmount(
  text: string,
  currency: string,
  positive: PositiveAmounts = "money_in",
): string | null {
  const amount = readNumber(text, currency);
  if (amount === null || isZero(amount)) return null;
  if (positive === "money_in") return amount;
  return amount.startsWith("-") ? amount.slice(1) : `-${amount}`;
}

/** The amount of a row that has one column for money out and one for money in. */
export function readOneOfTwo(
  moneyOut: string,
  moneyIn: string,
  currency: string,
): string | null {
  // An empty value and a zero both say that the other column has the amount.
  const outflow = readNumber(moneyOut || "0", currency);
  const inflow = readNumber(moneyIn || "0", currency);
  if (outflow === null || inflow === null) return null;
  if (outflow.startsWith("-") || inflow.startsWith("-")) return null;
  if (isZero(outflow) === isZero(inflow)) return null;
  return isZero(outflow) ? inflow : `-${outflow}`;
}
