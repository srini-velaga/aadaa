import {
  formatMonetaryAmount,
  isValidDecimalString,
} from "../account-balance-card-format";
import type { ChartAmount } from "./charts.types";

export const UNAVAILABLE = "Unavailable";

/** Falls back to US English so a malformed locale cannot break the page. */
export function resolveLocale(locale: string | undefined): string {
  try {
    return Intl.getCanonicalLocales(locale)[0] ?? "en-US";
  } catch {
    return "en-US";
  }
}

export function isSupportedCurrency(currency: string): boolean {
  return formatMonetaryAmount({ amount: "0", currency }) !== null;
}

/**
 * Formats a decimal string with every digit it carries. The shared account
 * formatter rounds to the currency's usual digits, which is right for a card
 * and wrong for a table that must match its source.
 */
export function formatExactAmount(
  amount: ChartAmount,
  currency: string,
  locale: string,
): string | null {
  if (
    amount === null ||
    !isValidDecimalString(amount) ||
    !isSupportedCurrency(currency)
  ) {
    return null;
  }
  const value = amount.trim();
  const digits = value.split(".")[1]?.length ?? 0;
  const style = {
    style: "currency",
    currency: currency.trim().toUpperCase(),
    signDisplay: "negative",
  } as const;
  try {
    const usual =
      new Intl.NumberFormat(locale, style).resolvedOptions()
        .maximumFractionDigits ?? 2;
    return new Intl.NumberFormat(locale, {
      ...style,
      maximumFractionDigits: Math.max(usual, digits),
    }).format(value as Intl.StringNumericLiteral);
  } catch {
    return null;
  }
}

/**
 * Rounds an exact decimal string to the currency's usual digits, or to `digits`
 * decimals, counted after the leading zeros of an amount under 1. An amount that
 * would read as zero keeps its digits.
 */
export function roundAmount(
  amount: string,
  currency: string,
  digits?: number,
): string {
  if (!isValidDecimalString(amount) || !isSupportedCurrency(currency)) {
    return amount;
  }
  const usual = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: currency.trim().toUpperCase(),
  }).resolvedOptions().maximumFractionDigits;
  const zeros = /^-?0+\.(0*)/.exec(amount.trim())?.[1].length ?? 0;
  const rounded = new Intl.NumberFormat("en-US", {
    useGrouping: false,
    // 20 is the most that older browsers accept.
    maximumFractionDigits:
      digits === undefined ? usual : Math.min(digits + zeros, 20),
  }).format(amount.trim() as Intl.StringNumericLiteral);
  return /[1-9]/.test(rounded) ? rounded : amount;
}

/** Prints a unitless decimal string, such as a quantity, with every digit. */
export function formatExactQuantity(
  quantity: string | undefined,
  locale: string,
): string | null {
  if (quantity === undefined || !isValidDecimalString(quantity)) return null;
  const value = quantity.trim();
  const digits = value.split(".")[1]?.length ?? 0;
  try {
    return new Intl.NumberFormat(locale, {
      maximumFractionDigits: digits,
    }).format(value as Intl.StringNumericLiteral);
  } catch {
    return null;
  }
}

/**
 * Text for a bar label: exact when it fits, then rounded to the currency's
 * usual digits, then compact. Returns "" when nothing honest fits, including
 * a small amount that would round to zero.
 */
export function formatBarAmount(
  amount: ChartAmount,
  currency: string,
  locale: string,
  maxLength: number,
): string {
  const exact = formatExactAmount(amount, currency, locale);
  if (amount === null || exact === null) return "";
  if (exact.length <= maxLength) return exact;
  const style = {
    style: "currency",
    currency: currency.trim().toUpperCase(),
    signDisplay: "negative",
  } as const;
  const value = amount.trim() as Intl.StringNumericLiteral;
  const isZero = !/[1-9]/.test(value);
  const compact = { notation: "compact", maximumFractionDigits: 1 } as const;
  for (const rounding of [{}, compact]) {
    const formatter = new Intl.NumberFormat(locale, { ...style, ...rounding });
    const text = formatter.format(value);
    const readsAsZero = text === formatter.format(0);
    if (text.length <= maxLength && (isZero || !readsAsZero)) return text;
  }
  return "";
}

/** Lossy. Use only for positions on a chart, never for text or arithmetic. */
export function toPlotNumber(amount: ChartAmount): number | null {
  if (amount === null || !isValidDecimalString(amount)) return null;
  const value = Number(amount);
  return Number.isFinite(value) ? value : null;
}

function toScaledIntegers(amounts: readonly string[]): bigint[] {
  const parts = amounts.map((amount) => amount.trim().split("."));
  const scale = Math.max(
    0,
    ...parts.map(([, decimals = ""]) => decimals.length),
  );
  return parts.map(([whole, decimals = ""]) =>
    BigInt(whole + decimals.padEnd(scale, "0")),
  );
}

/** Sorts largest first by exact value, with unknown amounts last. */
export function rankByAmount<Item extends { amount: ChartAmount }>(
  items: readonly Item[],
): Item[] {
  const known: { item: Item; amount: string }[] = [];
  const unknown: Item[] = [];
  for (const item of items) {
    if (item.amount !== null && isValidDecimalString(item.amount)) {
      known.push({ item, amount: item.amount });
    } else {
      unknown.push(item);
    }
  }
  const values = toScaledIntegers(known.map(({ amount }) => amount));
  return known
    .map(({ item }, index) => ({ item, value: values[index] }))
    .sort((a, b) => (a.value === b.value ? 0 : a.value > b.value ? -1 : 1))
    .map(({ item }) => item)
    .concat(unknown);
}

function percentFormatter(locale: string): (tenths: bigint) => string {
  const formatter = new Intl.NumberFormat(locale, {
    style: "percent",
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return (tenths) => {
    const size = tenths < 0n ? -tenths : tenths;
    const ratio = `${tenths < 0n ? "-" : ""}${size / 1000n}.${`${size % 1000n}`.padStart(3, "0")}`;
    return formatter.format(ratio as Intl.StringNumericLiteral);
  };
}

function sum(values: readonly bigint[]): bigint {
  return values.reduce((total, value) => total + value, 0n);
}

const isKnown = (amount: ChartAmount): amount is string =>
  amount !== null && isValidDecimalString(amount);

/** Adds decimal strings exactly. The result keeps as many decimals as the longest. */
export function addAmounts(amounts: readonly string[]): string {
  const digits = Math.max(
    0,
    ...amounts.map((amount) => amount.trim().split(".")[1]?.length ?? 0),
  );
  const total = sum(toScaledIntegers(amounts));
  const text = `${total < 0n ? -total : total}`.padStart(digits + 1, "0");
  const whole = text.slice(0, text.length - digits);
  const decimals = digits > 0 ? "." + text.slice(-digits) : "";
  return (total < 0n ? "-" : "") + whole + decimals;
}

/**
 * Share of the known total, rounded half away from zero to one decimal place
 * with integer arithmetic. Follows ADR 0008: negative amounts keep their sign,
 * so other shares can pass 100%, and a zero or negative total has no shares.
 */
export function sharesOfTotal(
  amounts: readonly ChartAmount[],
  locale: string,
): (string | null)[] | null {
  const values = toScaledIntegers(amounts.filter(isKnown));
  const total = sum(values);
  if (total <= 0n) return null;
  const percent = percentFormatter(locale);
  let next = 0;
  return amounts.map((amount) => {
    if (!isKnown(amount)) return null;
    const value = values[next++];
    const size = value < 0n ? -value : value;
    const tenths = (size * 2000n + total) / (total * 2n);
    if (tenths === 0n && value !== 0n) {
      return value > 0n ? `<${percent(1n)}` : `>${percent(-1n)}`;
    }
    return percent(value < 0n ? -tenths : tenths);
  });
}

/**
 * Valued holdings divided by the reported account value, as ADR 0008 defines
 * coverage. Returns null when it is unknown. Never clamped, and rounded away
 * from 100% so that nearly full coverage is not called full.
 */
export function coverageOfAccount(
  holdings: readonly ChartAmount[],
  accountValue: ChartAmount,
  locale: string,
): string | null {
  if (!isKnown(accountValue)) return null;
  const [account, ...values] = toScaledIntegers([
    accountValue,
    ...holdings.filter(isKnown),
  ]);
  const valued = sum(values);
  if (account <= 0n || valued < 0n) return null;
  const percent = percentFormatter(locale);
  const tenths =
    (valued * 1000n + (valued > account ? account - 1n : 0n)) / account;
  return tenths === 0n && valued > 0n ? `<${percent(1n)}` : percent(tenths);
}

/** Target number of steps on a numeric axis. */
export const AXIS_STEPS = 4;

/**
 * Tick labels for a numeric axis that covers the given drawn values. Keeps
 * enough digits that neighbouring ticks never share a label.
 */
export function axisFormatter(
  values: readonly number[],
  currency: string,
  locale: string,
): (value: number) => string {
  // Nothing is drawn without values, but the axis still needs a formatter.
  if (values.length === 0) return () => "";
  const min = Math.min(...values);
  const max = Math.max(...values);
  const largest = Math.max(Math.abs(min), Math.abs(max));
  const span = max - min || largest || 1;
  // Compact labels repeat when a small range sits on a large value.
  const compact = largest >= 10_000 && span >= largest / 10;
  const digits = Math.min(
    Math.max(Math.ceil(-Math.log10(span / AXIS_STEPS)), 0),
    20,
  );
  // Money reads as $0.50, not $0.5.
  const shown = digits === 0 ? 0 : Math.max(digits, 2);
  const formatter = new Intl.NumberFormat(locale, {
    style: "currency",
    currency: currency.trim().toUpperCase(),
    ...(compact
      ? {
          notation: "compact",
          minimumFractionDigits: 0,
          maximumFractionDigits: 2,
        }
      : { minimumFractionDigits: shown, maximumFractionDigits: shown }),
  });
  return (value) => formatter.format(value);
}
