import type { Recap, Recaps } from "../../components/recap/recap";
import { CARD } from "./fixtures";

const december: Recap = {
  month: "2025-12",
  income: "8000.00",
  spending: "6160.00",
  kept: "1840.00",
  percent: "23.00",
  missing: [],
  unsaved: false,
  undecided: false,
  one_sided: [],
  other_currencies: false,
  change: { income: "300.00", spending: "-120.00", kept: "420.00" },
  net_worth: {
    change: "1920.00",
    since: "2025-11-30",
    day: "2025-12-31",
    oldest_balance: null,
    partial: false,
  },
  rewards: "23.10",
};
const november: Recap = {
  ...december,
  month: "2025-11",
  income: "7700.00",
  spending: "6280.00",
  kept: "1420.00",
  percent: "18.44",
  change: null,
  net_worth: null,
  rewards: null,
};

/** Every review ends with the same November, which has nothing before it. */
export function recaps(name: string): Recaps | null {
  if (name === "failing") return null;
  const first: Record<string, Partial<Recap>> = {
    overspent: {
      income: "0.00",
      spending: "512.34",
      kept: "-512.34",
      percent: null,
      change: { income: "-7700.00", spending: "-5767.66", kept: "-1932.34" },
      net_worth: { ...december.net_worth!, change: "-88.10" },
      rewards: "-0.90",
    },
    missing: {
      kept: null,
      percent: null,
      missing: [CARD],
      change: null,
      net_worth: null,
      rewards: null,
    },
    unsaved: { percent: null, unsaved: true, change: null },
    copies: { percent: null, undecided: true },
    undecided: { percent: null, undecided: true },
    currencies: { percent: null, other_currencies: true, change: null },
    left_out: {
      one_sided: [
        {
          id: "00000000-0000-4000-8000-000000000001",
          account_id: CARD,
          posted_on: "2025-12-20",
          merchant: "Synthetic transfer",
          amount: "-900.00",
          currency: "USD",
        },
      ],
      net_worth: { ...december.net_worth!, partial: true },
    },
    stale: {
      net_worth: { ...december.net_worth!, oldest_balance: "2025-10-03" },
    },
  };
  return {
    as_of: "2026-01-09T13:25:00Z",
    currency: "USD",
    warnings:
      name === "copies"
        ? [
            {
              code: "possible_copies",
              message:
                "1 account is left out because it may be a copy of one you already have.",
              account_ids: [CARD],
              transaction_ids: [],
            },
          ]
        : [],
    months: name === "empty" ? [] : [{ ...december, ...first[name] }, november],
  };
}
