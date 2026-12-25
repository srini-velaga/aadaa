import type { CashFlowData } from "./charts.types";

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

/** Precise amounts and long currency symbols squeeze the narrowest layout. */
export const syntheticLongAmounts: CashFlowData = {
  currency: "MXN",
  months: [
    {
      period: "2026-01",
      income: "12345678.90",
      spending: "152415.012345678901234567890123456789",
      net: "12193263.887654321098765432109876543211",
    },
    {
      period: "2026-02",
      income: "12345678.90",
      spending: null,
      net: null,
    },
  ],
};
