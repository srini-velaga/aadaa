import type { AccountType, MonetaryAmount } from "./account-balance-card.types";

const DECIMAL_PATTERN = /^-?\d+(?:\.\d+)?$/;
const CURRENCY_CODE_PATTERN = /^[A-Z]{3}$/;
const ACCOUNT_MASK_PATTERN = /^\d{4}$/;

const SUPPORTED_CURRENCIES: ReadonlySet<string> | null =
  typeof Intl.supportedValuesOf === "function"
    ? new Set(Intl.supportedValuesOf("currency"))
    : null;

export const ACCOUNT_TYPE_LABELS: Record<AccountType, string> = {
  checking: "Checking",
  savings: "Savings",
  credit_card: "Credit card",
  investment: "Investment",
  cash: "Cash",
  loan: "Loan",
};

export function isValidDecimalString(value: string): boolean {
  return DECIMAL_PATTERN.test(value.trim());
}

/**
 * Formats an exact decimal string with an ISO 4217 currency code using
 * Intl.NumberFormat without converting to IEEE-754 floating point.
 * Returns null if the input amount or currency code is invalid so callers
 * can display an unavailable state instead of fabricating zero.
 */
export function formatMonetaryAmount(
  money: MonetaryAmount,
  locale = "en-US",
): string | null {
  const normalizedAmount = money.amount.trim();
  const normalizedCurrency = money.currency.trim().toUpperCase();

  if (
    !DECIMAL_PATTERN.test(normalizedAmount) ||
    !CURRENCY_CODE_PATTERN.test(normalizedCurrency) ||
    (SUPPORTED_CURRENCIES !== null &&
      !SUPPORTED_CURRENCIES.has(normalizedCurrency))
  ) {
    return null;
  }

  try {
    const formatter = new Intl.NumberFormat(locale, {
      style: "currency",
      currency: normalizedCurrency,
      signDisplay: "auto",
    });

    // ECMA-402 accepts decimal string numeric literals directly so large or
    // high-precision balances do not lose digits via Number().
    return formatter.format(
      normalizedAmount as unknown as Intl.StringNumericLiteral,
    );
  } catch {
    return null;
  }
}

export interface FormattedTimestamp {
  dateTime: string;
  label: string;
}

/**
 * Formats an ISO timestamp deterministically using an explicit time zone
 * (defaulting to UTC) to avoid SSR/client hydration mismatches.
 */
export function formatTimestamp(
  isoTimestamp: string,
  locale = "en-US",
  timeZone = "UTC",
): FormattedTimestamp | null {
  const parsed = new Date(isoTimestamp);
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }

  try {
    const formatter = new Intl.DateTimeFormat(locale, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZone,
      timeZoneName: "short",
    });

    return {
      dateTime: parsed.toISOString(),
      label: formatter.format(parsed),
    };
  } catch {
    return {
      dateTime: parsed.toISOString(),
      label: parsed.toISOString(),
    };
  }
}

export function getDefaultBalanceLabel(
  accountType: AccountType,
  amount: string,
): string {
  const isNegative = amount.trim().startsWith("-");
  if (accountType === "credit_card") {
    return isNegative ? "Credit balance" : "Current balance owed";
  }
  if (accountType === "loan") {
    return "Principal balance";
  }
  if (accountType === "investment") {
    return "Total account value";
  }
  return "Current balance";
}

export function normalizeAccountMask(mask?: string): string | null {
  if (!mask) {
    return null;
  }
  const trimmed = mask.trim();
  return ACCOUNT_MASK_PATTERN.test(trimmed) ? trimmed : null;
}
