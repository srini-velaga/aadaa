import type { Recap, Recaps } from "../../components/cash-flow-view/model";
import { AS_OF } from "./cash";
import { CARD } from "./fixtures";

type Parts = NonNullable<NonNullable<Recap["change"]>["parts"]>;

const market = {
  name: "Maple Market",
  change: "-72.00",
  rest: "-26.00",
  alone: false,
};
const category = (
  name: string,
  amount: string,
  before: string,
  change: string,
) => ({ category: name, amount, before, change, party: null });
const parts: Parts = {
  threshold: "50",
  headlines: [
    { part: "kept", category: null, change: "468.00", party: null },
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
    {
      part: "spending",
      category: "groceries",
      change: "-98.00",
      party: market,
    },
  ],
  sources: [
    {
      name: "Synthetic Employer",
      amount: "4800.00",
      before: "4500.00",
      change: "300.00",
    },
  ],
  categories: [
    category("housing", "1250.00", "1250.00", "0"),
    {
      ...category("groceries", "478.00", "576.00", "-98.00"),
      party: market,
    },
    category("transport", "284.00", "300.00", "-16.00"),
    category("dining", "210.20", "250.00", "-39.80"),
    category("utilities", "89.80", "104.00", "-14.20"),
  ],
};

const november: Recap = {
  month: "2026-11",
  income: "4800.00",
  spending: "2312.00",
  kept: "2488.00",
  percent: "51.83",
  missing: [],
  unsaved: false,
  undecided: false,
  one_sided: [],
  other_currencies: false,
  change: { income: "300.00", spending: "-168.00", kept: "468.00", parts },
  net_worth: {
    change: "1960.00",
    since: "2026-10-31",
    day: "2026-11-30",
    oldest_balance: null,
    partial: false,
  },
  rewards: "25.60",
};
const october: Recap = {
  ...november,
  month: "2026-10",
  income: "4500.00",
  spending: "2480.00",
  kept: "2020.00",
  percent: "44.89",
  change: null,
  net_worth: null,
  rewards: null,
};
/** More of them, for someone who imported two years. */
const imported = Array.from({ length: 21 }, (_, i) => ({
  ...october,
  month: `${2026 - Math.floor((i + 3) / 12)}-${String(12 - ((i + 3) % 12)).padStart(2, "0")}`,
}));

/** Every list ends with the same October, which has nothing before it. */
export function recaps(name: string): Recaps | null {
  if (name === "failing") return null;
  const first: Record<string, Partial<Recap>> = {
    overspent: {
      income: "1800.00",
      kept: "-512.00",
      percent: null,
      change: {
        income: "-2700.00",
        spending: "-168.00",
        kept: "-2532.00",
        parts: {
          ...parts,
          headlines: [
            { ...parts.headlines[1], change: "-2700.00" },
            { ...parts.headlines[0], change: "-2532.00" },
            parts.headlines[2],
          ],
          sources: [
            { ...parts.sources[0], amount: "1800.00", change: "-2700.00" },
          ],
        },
      },
      net_worth: { ...november.net_worth!, change: "312.00" },
    },
    missing: {
      income: "2400.00",
      spending: "892.40",
      kept: null,
      percent: null,
      missing: [CARD],
      change: null,
      net_worth: null,
      rewards: null,
    },
    // It has transactions until then, so the month looks complete.
    stopped: { kept: null, percent: null, missing: [CARD], change: null },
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
        spending: "-168.00",
        kept: "468.00",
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
          posted_on: "2026-11-20",
          merchant: "Synthetic transfer",
          amount: "-900.00",
          currency: "USD",
        },
      ],
      net_worth: { ...november.net_worth!, partial: true },
    },
    // Two years of transactions on the first day, and one balance.
    signup: { net_worth: null },
    stale: {
      net_worth: { ...november.net_worth!, oldest_balance: "2026-09-03" },
    },
  };
  return {
    as_of: AS_OF,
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
    months:
      name === "empty" || name === "importing"
        ? []
        : [
            { ...november, ...first[name] },
            // The card was not known yet before.
            ...(name === "missing" ? [] : [october]),
            ...(name === "signup" ? imported : []),
          ],
  };
}
