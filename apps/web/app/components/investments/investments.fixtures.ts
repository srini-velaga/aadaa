import type { InvestmentsData } from "./investments.types";

export const syntheticInvestments: InvestmentsData = {
  currency: "USD",
  accountValue: "500.00",
  accountAsOf: "2026-01-01",
  holdingsAsOf: "2025-12-31",
  cash: "50.00",
  coverage: { included: 2, total: 3, unit: "securities" },
  positions: [
    {
      id: "maple",
      name: "Maple International Small Company and Emerging Markets Diversified Equity Index Fund, Institutional Class",
      currency: "USD",
      quantity: "3",
      price: "100.00",
      priceAsOf: "2025-12-31",
      value: "300.00",
    },
    {
      id: "birch",
      name: "Birch Solar",
      currency: "USD",
      quantity: "2",
      price: "25.00",
      priceAsOf: "2025-12-23",
      value: "50.00",
    },
    {
      id: "cedar",
      name: "Cedar Bond",
      currency: "USD",
      quantity: "0.1234567890123456789",
      price: null,
      priceAsOf: null,
      value: null,
    },
    {
      id: "sold",
      name: "Sold Fund",
      currency: "USD",
      quantity: "0.000",
      price: "10.00",
      priceAsOf: "2025-12-31",
      value: "0.00",
    },
  ],
};
