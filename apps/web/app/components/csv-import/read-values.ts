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

/** The one format that a date fits. No date fits two of them. */
export const formatOf = (text: string) =>
  FORMATS.find((format) => readDate(text, format)) ?? null;

export const isDate = (text: string) => formatOf(text) !== null;

/** The exact amount with money in as positive, or null if it can't be used. */
export function readAmount(
  text: string,
  positive: PositiveAmounts = "money_in",
  currency = "USD",
): string | null {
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
    !/[1-9]/.test(whole + minor)
  )
    return null;
  const out = signs.includes("-") !== (positive === "money_out");
  return `${out ? "-" : ""}${whole || "0"}${minor && `.${minor}`}`;
}
