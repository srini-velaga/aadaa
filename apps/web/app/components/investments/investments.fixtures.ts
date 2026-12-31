import type { InvestmentsData, PortfolioAccount } from "./investments.types";

export const syntheticInvestments: InvestmentsData = {
  currency: "USD",
  accountValue: "500.00",
  accountAsOf: "2026-01-01",
  holdingsAsOf: "2025-12-31",
  cash: "50.00",
  positions: [
    {
      security_id: "maple",
      symbol: null,
      name: "Maple International Small Company and Emerging Markets Diversified Equity Index Fund, Institutional Class",
      quantity: "3",
      status: "valued",
      share: "0.750000",
      price: { amount: "100.00", currency: "USD" },
      value: { amount: "300.00", currency: "USD" },
    },
    {
      security_id: "birch",
      symbol: null,
      name: "Birch Solar",
      quantity: "2",
      status: "valued",
      share: "0.125000",
      price: { amount: "25.00", currency: "USD" },
      value: { amount: "50.00", currency: "USD" },
    },
    {
      security_id: "cedar",
      symbol: null,
      name: "Cedar Bond",
      quantity: "0.1234567890123456789",
      status: "unpriced",
      share: null,
      price: null,
      value: null,
    },
    {
      security_id: "sold",
      symbol: null,
      name: "Sold Fund",
      quantity: "0.000",
      status: "valued",
      share: null,
      price: { amount: "10.00", currency: "USD" },
      value: { amount: "0.00", currency: "USD" },
    },
  ],
};

type Position = InvestmentsData["positions"][number];

const BROKERAGE = "brokerage";
const RETIREMENT = "retirement";
const AS_OF = "2025-12-30T21:00:00Z";
const usd = (amount: number | null) =>
  amount === null ? null : { amount: amount.toFixed(2), currency: "USD" };

function position(
  security_id: string,
  name: string,
  price: number | null,
  held: Record<string, number>,
): Position {
  const units = Object.values(held).reduce((sum, count) => sum + count, 0);
  const worth = (count: number) => usd(price === null ? null : price * count);
  return {
    security_id,
    name,
    symbol: null,
    quantity: `${units}`,
    price: usd(price),
    value: worth(units),
    share: null,
    status: price === null ? "unpriced" : "valued",
    parts: Object.entries(held).map(([account_id, count]) => ({
      account_id,
      as_of: AS_OF,
      quantity: `${count}`,
      price: usd(price),
      value: worth(count),
    })),
  };
}

const stocks = position("stocks", "US stocks", 100, { [BROKERAGE]: 60 });
const abroad = position("abroad", "International stocks", 60, {
  [BROKERAGE]: 40,
});
const estate = position("estate", "Real estate", 80, { [BROKERAGE]: 15 });

/** The accounts of RKI-254: $12,000 and $21,000, with bonds in both. */
export const brokerage: InvestmentsData = {
  currency: "USD",
  accountValue: "12000.00",
  accountAsOf: "2025-12-30",
  holdingsAsOf: "2025-12-30",
  institution: "Alder Invest",
  cash: "600.00",
  positions: [
    stocks,
    abroad,
    position("bonds", "Bonds", 60, { [BROKERAGE]: 30 }),
    estate,
  ],
};

export const missingPrice: InvestmentsData = {
  ...brokerage,
  positions: [
    ...brokerage.positions.slice(0, 3),
    position("estate", "Real estate", null, { [BROKERAGE]: 15 }),
  ],
};

export const singleHolding: InvestmentsData = {
  ...brokerage,
  cash: "0.00",
  positions: [position("stocks", "US stocks", 100, { [BROKERAGE]: 120 })],
};

const account = (
  account_id: string,
  name: string,
  amount: string,
): PortfolioAccount => ({
  account_id,
  name,
  institution_name: "Alder Invest",
  currency: "USD",
  account_value: { amount, as_of: "2025-12-30", observed_at: AS_OF },
  holdings_as_of: AS_OF,
  status: "counted",
});

export const portfolio: InvestmentsData & {
  portfolio: NonNullable<InvestmentsData["portfolio"]>;
} = {
  currency: "USD",
  accountValue: "33000.00",
  accountAsOf: null,
  holdingsAsOf: "2025-12-30",
  cash: "1200.00",
  positions: [
    stocks,
    abroad,
    position("bonds", "Bonds", 60, { [BROKERAGE]: 30, [RETIREMENT]: 40 }),
    estate,
    position("target", "Target date fund", 90, { [RETIREMENT]: 200 }),
  ],
  portfolio: {
    accounts: [
      account(BROKERAGE, "Brokerage", "12000.00"),
      account(RETIREMENT, "Retirement", "21000.00"),
    ],
    cash: [
      { account_id: BROKERAGE, as_of: AS_OF, amount: "600.00" },
      { account_id: RETIREMENT, as_of: AS_OF, amount: "600.00" },
    ],
    cashUnavailable: [],
  },
};
