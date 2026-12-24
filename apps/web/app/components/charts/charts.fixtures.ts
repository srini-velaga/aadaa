import type {
  AllocationData,
  CashFlowData,
  NetWorthData,
  SpendingData,
} from "./charts.types";

/** Synthetic fixtures. Every name, amount and date here is fictional. */

const AS_OF = "2026-12-23T15:30:00.000Z";

/** April and May are unknown. August stands alone between two gaps. */
export const syntheticNetWorth: NetWorthData = {
  currency: "USD",
  interval: "month",
  asOf: AS_OF,
  coverage: { included: 4, total: 4, unit: "accounts" },
  points: [
    { period: "2026-01", amount: "41250.10" },
    { period: "2026-02", amount: "42118.75" },
    { period: "2026-03", amount: "40987.00" },
    { period: "2026-04", amount: null },
    { period: "2026-05", amount: null },
    { period: "2026-06", amount: "43760.42" },
    { period: "2026-07", amount: null },
    { period: "2026-08", amount: "44901.33" },
    // September is absent from the list, which is also a gap.
    { period: "2026-10", amount: "46020.90" },
    { period: "2026-11", amount: "38110.905", partial: true },
    { period: "2026-12", amount: "47655.18" },
  ],
};

/** March is unknown. June is a measured zero for income. */
export const syntheticCashFlow: CashFlowData = {
  currency: "USD",
  asOf: AS_OF,
  coverage: { included: 4, total: 4, unit: "accounts" },
  months: [
    {
      period: "2026-01",
      income: "5200.00",
      spending: "3815.42",
      net: "1384.58",
    },
    {
      period: "2026-02",
      income: "5200.00",
      spending: "4102.10",
      net: "1097.90",
    },
    { period: "2026-03", income: null, spending: null, net: null },
    {
      period: "2026-04",
      income: "5450.00",
      spending: "3990.05",
      net: "1459.95",
    },
    {
      period: "2026-05",
      income: "5450.00",
      spending: "6120.75",
      net: "-670.75",
    },
    { period: "2026-06", income: "0.00", spending: "2875.30", net: "-2875.30" },
  ],
};

export const syntheticSpending: SpendingData = {
  currency: "USD",
  asOf: AS_OF,
  coverage: {
    included: 4,
    total: 4,
    unit: "accounts",
    notes: ["2 pending purchases are not included."],
  },
  categories: [
    { id: "groceries", name: "Groceries", amount: "642.18" },
    { id: "housing", name: "Housing", amount: "1850.00" },
    { id: "travel", name: "Travel", amount: "-45.00" },
    { id: "dining", name: "Dining and takeaway", amount: "318.64" },
    { id: "transport", name: "Transport", amount: "204.07" },
    { id: "gifts", name: "Gifts", amount: "0.00" },
  ],
};

export const syntheticAllocation: AllocationData = {
  currency: "USD",
  asOf: AS_OF,
  accountValue: "36790.44",
  holdings: [
    {
      id: "us",
      name: "Synthetic US Stock Fund",
      quantity: "82.125",
      amount: "16400.25",
    },
    {
      id: "intl",
      name: "Synthetic International Fund",
      quantity: "140",
      amount: "8210.11",
    },
    {
      id: "bond",
      name: "Synthetic Bond Fund",
      quantity: "51.8008",
      amount: "5180.08",
    },
    { id: "cash", name: "Cash", amount: "3000.00" },
    {
      id: "private",
      name: "Synthetic Private Note",
      quantity: "25",
      amount: null,
    },
  ],
};

/** Precise amounts and long currency symbols squeeze the narrowest layout. */
export const syntheticLongAmounts: SpendingData = {
  currency: "MXN",
  categories: [
    { id: "large", name: "Housing", amount: "12345678.90" },
    {
      id: "precise",
      name: "Fees",
      amount: "152415.012345678901234567890123456789",
    },
  ],
};

/** Names come from people and providers, so some have no place to wrap. */
export const syntheticLongNames: SpendingData = {
  currency: "USD",
  categories: [
    { id: "priced", name: "SyntheticPriced".repeat(6), amount: "120.00" },
    { id: "unknown", name: "SyntheticUnknown".repeat(6), amount: null },
  ],
};
