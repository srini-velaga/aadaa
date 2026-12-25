import type { AllocationData, CashFlowData } from "./charts.types";

/** Synthetic fixtures. Every name, amount and date here is fictional. */

const AS_OF = "2026-12-23T15:30:00.000Z";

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
export const syntheticLongAmounts: AllocationData = {
  currency: "MXN",
  accountValue: null,
  holdings: [
    { id: "large", name: "Large fund", amount: "12345678.90" },
    {
      id: "precise",
      name: "Small fund",
      amount: "152415.012345678901234567890123456789",
    },
  ],
};

/** Names come from people and providers, so some have no place to wrap. */
export const syntheticLongNames: AllocationData = {
  currency: "USD",
  accountValue: null,
  holdings: [
    { id: "priced", name: "SyntheticPriced".repeat(6), amount: "120.00" },
    { id: "unknown", name: "SyntheticUnknown".repeat(6), amount: null },
  ],
};
