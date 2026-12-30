import type { Recap, Recaps } from "../../components/recap/recap";
import { CARD } from "./fixtures";

type Parts = NonNullable<NonNullable<Recap["change"]>["parts"]>;

const cafe = {
  name: "Corner Café",
  change: "112.00",
  rest: "33.00",
  alone: false,
};
const parts: Parts = {
  threshold: "50",
  headlines: [
    { part: "kept", category: null, change: "420.00", party: null },
    {
      part: "income",
      category: null,
      change: "300.00",
      party: {
        name: "Synthetic Employer",
        change: "300.00",
        rest: "0",
        alone: true,
      },
    },
    { part: "spending", category: "dining", change: "145.00", party: cafe },
  ],
  sources: [
    {
      name: "Synthetic Employer",
      amount: "8000.00",
      before: "7700.00",
      change: "300.00",
    },
  ],
  categories: [
    {
      category: "housing",
      amount: "3200.00",
      before: "3200.00",
      change: "0",
      party: null,
    },
    {
      category: "groceries",
      amount: "2655.00",
      before: "2780.00",
      change: "-125.00",
      party: null,
    },
    {
      category: "travel",
      amount: "0",
      before: "140.00",
      change: "-140.00",
      party: null,
    },
    {
      category: "dining",
      amount: "305.00",
      before: "160.00",
      change: "145.00",
      party: cafe,
    },
  ],
};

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
  change: { income: "300.00", spending: "-120.00", kept: "420.00", parts },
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
      change: {
        income: "-7700.00",
        spending: "-5767.66",
        kept: "-1932.34",
        parts: {
          ...parts,
          headlines: [
            { ...parts.headlines[1], change: "-7700.00", party: null },
            { ...parts.headlines[2], change: "-5767.66", party: null },
            { ...parts.headlines[0], change: "-1932.34" },
          ],
          sources: [],
          categories: [],
        },
      },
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
    quiet: {
      change: {
        income: "0",
        spending: "12.00",
        kept: "-12.00",
        parts: { ...parts, headlines: [], sources: [], categories: [] },
      },
    },
    "old-parts": {
      // What the API answered before it had them.
      change: {
        income: "300.00",
        spending: "-120.00",
        kept: "420.00",
      } as Recap["change"],
    },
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
