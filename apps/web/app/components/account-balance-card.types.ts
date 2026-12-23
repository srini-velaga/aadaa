export type AccountType =
  "checking" | "savings" | "credit_card" | "investment" | "cash" | "loan";

export type CardSurface = "sage" | "paper";

export type HeadingLevel = "h2" | "h3" | "h4";

export type AccountFreshness = "current" | "stale";

export interface MonetaryAmount {
  /** Exact decimal string, e.g. "4285.50" or "-312.40". */
  amount: string;
  /** ISO 4217 currency code, e.g. "USD", "EUR". */
  currency: string;
}

interface AccountBalanceCardSharedProps {
  /** Visual card surface aligned with Folio palette. */
  surface?: CardSurface;
  /** Heading element used for the card title to match surrounding hierarchy. */
  headingLevel?: HeadingLevel;
  /** Additional classes for layout integration (e.g. grid placement). */
  className?: string;
  /** BCP 47 locale used to format currency and timestamps. */
  locale?: string;
  /** Explicit IANA time zone for deterministic SSR/client timestamps. */
  timeZone?: string;
}

export interface PopulatedAccountBalanceCardProps extends AccountBalanceCardSharedProps {
  state: "populated";
  accountName: string;
  accountType: AccountType;
  balance: MonetaryAmount;
  lastUpdatedAt: string;
  institutionName?: string;
  accountMask?: string;
  availableBalance?: MonetaryAmount;
  balanceLabel?: string;
  freshness?: AccountFreshness;
  statusNote?: string;
}

export interface LoadingAccountBalanceCardProps extends AccountBalanceCardSharedProps {
  state: "loading";
  /** Optional screen-reader label describing what is loading. */
  loadingLabel?: string;
}

export interface EmptyAccountBalanceCardProps extends AccountBalanceCardSharedProps {
  state: "empty";
  title?: string;
  description?: string;
}

export interface UnavailableAccountBalanceCardProps extends AccountBalanceCardSharedProps {
  state: "unavailable";
  accountName?: string;
  accountType?: AccountType;
  institutionName?: string;
  accountMask?: string;
  reason?: string;
  lastUpdatedAt?: string;
}

export type AccountBalanceCardProps =
  | PopulatedAccountBalanceCardProps
  | LoadingAccountBalanceCardProps
  | EmptyAccountBalanceCardProps
  | UnavailableAccountBalanceCardProps;
