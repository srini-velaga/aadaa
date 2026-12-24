import type {
  EmptyAccountBalanceCardProps,
  LoadingAccountBalanceCardProps,
  PopulatedAccountBalanceCardProps,
  UnavailableAccountBalanceCardProps,
} from "./account-balance-card.types";

/**
 * Synthetic fixtures for UI development, component tests, and visual review.
 * All names, institutions, masks, balances, and timestamps are fictional.
 */
export const syntheticCheckingAccount: PopulatedAccountBalanceCardProps = {
  state: "populated",
  accountName: "Everyday Checking",
  accountType: "checking",
  institutionName: "aadaa Demo Bank",
  accountMask: "4821",
  balance: { amount: "4285.50", currency: "USD" },
  availableBalance: { amount: "4110.25", currency: "USD" },
  lastUpdatedAt: "2026-12-23T15:30:00.000Z",
  freshness: "current",
};

export const syntheticSavingsAccount: PopulatedAccountBalanceCardProps = {
  state: "populated",
  accountName: "Emergency Savings",
  accountType: "savings",
  institutionName: "aadaa Demo Bank",
  accountMask: "9042",
  balance: { amount: "18450.00", currency: "USD" },
  lastUpdatedAt: "2026-12-23T15:30:00.000Z",
  freshness: "current",
};

export const syntheticCreditCardAccount: PopulatedAccountBalanceCardProps = {
  state: "populated",
  accountName: "Sapphire Rewards",
  accountType: "credit_card",
  institutionName: "Demo Credit Union",
  accountMask: "7734",
  balance: { amount: "642.18", currency: "USD" },
  lastUpdatedAt: "2026-12-23T14:45:00.000Z",
  freshness: "current",
};

export const syntheticBrokerageAccount: PopulatedAccountBalanceCardProps = {
  state: "populated",
  accountName: "Individual Brokerage",
  accountType: "investment",
  institutionName: "Northstar Synthetic Securities",
  accountMask: "2210",
  balance: { amount: "32790.44", currency: "USD" },
  lastUpdatedAt: "2026-12-22T21:00:00.000Z",
  freshness: "stale",
  statusNote: "Update delayed",
};

export const syntheticEuroCashAccount: PopulatedAccountBalanceCardProps = {
  state: "populated",
  accountName: "Travel Cash Reserve",
  accountType: "cash",
  institutionName: "Manual entry",
  balance: { amount: "950.00", currency: "EUR" },
  lastUpdatedAt: "2026-12-20T12:00:00.000Z",
  statusNote: "Manual",
};

export const syntheticLoadingState: LoadingAccountBalanceCardProps = {
  state: "loading",
  loadingLabel: "Loading Everyday Checking balance",
};

export const syntheticEmptyState: EmptyAccountBalanceCardProps = {
  state: "empty",
};

export const syntheticUnavailableWithMeta: UnavailableAccountBalanceCardProps =
  {
    state: "unavailable",
    accountName: "Joint Reserve Checking",
    accountType: "checking",
    institutionName: "aadaa Demo Bank",
    accountMask: "3390",
    reason: "Connection needs attention. Previous balance is not shown.",
    lastUpdatedAt: "2026-12-21T09:15:00.000Z",
  };

export const syntheticUnavailableGeneric: UnavailableAccountBalanceCardProps = {
  state: "unavailable",
  reason: "Balance data is temporarily unavailable. Please try again later.",
};

export const syntheticAccountCardFixtures = {
  checking: syntheticCheckingAccount,
  savings: syntheticSavingsAccount,
  creditCard: syntheticCreditCardAccount,
  brokerage: syntheticBrokerageAccount,
  euroCash: syntheticEuroCashAccount,
  loading: syntheticLoadingState,
  empty: syntheticEmptyState,
  unavailableWithMeta: syntheticUnavailableWithMeta,
  unavailableGeneric: syntheticUnavailableGeneric,
};
