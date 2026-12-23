import type { ManualAccountRecord } from "./manual-accounts.types";

/**
 * Synthetic manual account fixtures for isolated UI previews and tests.
 * No real user data, account numbers, or credentials.
 */
export const syntheticPinecrestChecking: ManualAccountRecord = {
  id: "acct-synth-checking",
  name: "Pinecrest Household Checking",
  classification: "asset",
  accountType: "checking",
  currency: "USD",
  institutionName: "Pinecrest Credit Union (synthetic)",
  currentBalance: {
    amount: "4285.50",
    currency: "USD",
    asOfDate: "2026-12-20",
    note: "Manual statement check",
  },
  balanceHistory: [
    {
      amount: "4285.50",
      currency: "USD",
      asOfDate: "2026-12-20",
      note: "Manual statement check",
    },
    {
      amount: "3910.25",
      currency: "USD",
      asOfDate: "2026-12-10",
      note: "After rent draft",
    },
    {
      amount: "4500.00",
      currency: "USD",
      asOfDate: "2026-12-01",
      note: "Opening manual entry",
    },
  ],
  archivedAt: null,
};

export const syntheticCedarZeroCash: ManualAccountRecord = {
  id: "acct-synth-zero-cash",
  name: "Cedar Travel Envelope",
  classification: "asset",
  accountType: "cash",
  currency: "USD",
  currentBalance: {
    amount: "0.00",
    currency: "USD",
    asOfDate: "2026-12-18",
    note: "Explicitly counted as zero",
  },
  balanceHistory: [
    {
      amount: "0.00",
      currency: "USD",
      asOfDate: "2026-12-18",
      note: "Explicitly counted as zero",
    },
    {
      amount: "145.00",
      currency: "USD",
      asOfDate: "2026-12-02",
    },
  ],
  archivedAt: null,
};

export const syntheticBirchUnbalancedSavings: ManualAccountRecord = {
  id: "acct-synth-missing-savings",
  name: "Birch Rainy Day Savings",
  classification: "asset",
  accountType: "savings",
  currency: "USD",
  institutionName: "Birch Bank (synthetic)",
  currentBalance: null,
  balanceHistory: [],
  archivedAt: null,
};

export const syntheticHarborCreditCard: ManualAccountRecord = {
  id: "acct-synth-credit-card",
  name: "Harbor Rewards Card",
  classification: "debt",
  accountType: "credit_card",
  currency: "USD",
  institutionName: "Harbor Financial (synthetic)",
  currentBalance: {
    amount: "-312.40",
    currency: "USD",
    asOfDate: "2026-12-19",
    note: "Entered with leading minus; domain layer owns sign rules",
  },
  balanceHistory: [
    {
      amount: "-312.40",
      currency: "USD",
      asOfDate: "2026-12-19",
      note: "Entered with leading minus; domain layer owns sign rules",
    },
    {
      amount: "-540.00",
      currency: "USD",
      asOfDate: "2026-12-05",
    },
  ],
  archivedAt: null,
};

export const syntheticRidgeAutoLoan: ManualAccountRecord = {
  id: "acct-synth-auto-loan",
  name: "Ridge Auto Loan",
  classification: "debt",
  accountType: "loan",
  currency: "USD",
  currentBalance: {
    amount: "14850.00",
    currency: "USD",
    asOfDate: "2026-12-01",
    note: "Principal entered unsigned; domain layer owns sign rules",
  },
  balanceHistory: [
    {
      amount: "14850.00",
      currency: "USD",
      asOfDate: "2026-12-01",
      note: "Principal entered unsigned; domain layer owns sign rules",
    },
    {
      amount: "15210.00",
      currency: "USD",
      asOfDate: "2026-11-01",
    },
  ],
  archivedAt: null,
};

export const syntheticMapleEuroTravel: ManualAccountRecord = {
  id: "acct-synth-eur-cash",
  name: "Maple EUR Cash",
  classification: "asset",
  accountType: "cash",
  currency: "EUR",
  currentBalance: {
    amount: "620.00",
    currency: "EUR",
    asOfDate: "2026-12-10",
  },
  balanceHistory: [
    {
      amount: "620.00",
      currency: "EUR",
      asOfDate: "2026-12-10",
    },
  ],
  archivedAt: null,
};

export const syntheticArchivedOldSavings: ManualAccountRecord = {
  id: "acct-synth-archived-savings",
  name: "Alder Former Savings",
  classification: "asset",
  accountType: "savings",
  currency: "USD",
  currentBalance: {
    amount: "1200.00",
    currency: "USD",
    asOfDate: "2026-08-15",
    note: "Final balance before closing",
  },
  balanceHistory: [
    {
      amount: "1200.00",
      currency: "USD",
      asOfDate: "2026-08-15",
      note: "Final balance before closing",
    },
    {
      amount: "1050.00",
      currency: "USD",
      asOfDate: "2026-07-15",
    },
  ],
  archivedAt: "2026-09-01",
};

export const syntheticManualAccounts: readonly ManualAccountRecord[] = [
  syntheticPinecrestChecking,
  syntheticCedarZeroCash,
  syntheticBirchUnbalancedSavings,
  syntheticHarborCreditCard,
  syntheticRidgeAutoLoan,
  syntheticMapleEuroTravel,
  syntheticArchivedOldSavings,
];
