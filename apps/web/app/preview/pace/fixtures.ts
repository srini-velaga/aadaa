import type { Pace } from "../../components/spending/pace";

export const CARD = "00000000-0000-4000-8000-000000000001";
export const CHECKING = "00000000-0000-4000-8000-000000000002";
export const accounts = [
  { id: CARD, name: "Synthetic travel card", kind: "credit_card" },
  { id: CHECKING, name: "Synthetic checking", kind: "checking" },
];

const cents = (value: number) => (value / 100).toFixed(2);

/** Spent by the end of each day, from what was spent on some of them, in cents. */
function byDay(length: number, spent: Record<number, number>) {
  let total = 0;
  return Array.from({ length }, (_, index) => (total += spent[index + 1] ?? 0));
}

type Purchase = [
  day: number,
  cents: number,
  merchant: string,
  category: string,
];
/** What December has in a synthetic home. It adds up to $2,140.80. */
const DECEMBER: Purchase[] = [
  [1, 125000, "Cedar Apartments", "housing"],
  [2, 6850, "Maple Market", "groceries"],
  [3, 6230, "Orchard Foods", "groceries"],
  [5, 5510, "Oak Fuel", "transport"],
  [6, 3120, "Birch Café", "dining"],
  [8, 5430, "Maple Market", "groceries"],
  [10, 8980, "City Power", "utilities"],
  [12, 5240, "Oak Fuel", "transport"],
  [13, 4200, "Juniper Kitchen", "dining"],
  [15, 7140, "Maple Market", "groceries"],
  [18, 4530, "Orchard Foods", "groceries"],
  [20, 5210, "Oak Fuel", "transport"],
  [21, 3800, "Juniper Kitchen", "dining"],
  [22, 4620, "Maple Market", "groceries"],
  [24, 2900, "Birch Café", "dining"],
  [26, 6000, "Metro Rail", "transport"],
  [28, 4500, "Harbor Parking", "transport"],
  [30, 4820, "Maple Market", "groceries"],
];
const REPAIR: Purchase = [16, 70000, "Park Auto", "other"];

/** The purchases of this month: a new account, half a year, and one with a repair. */
export function purchasesOf(name: string): Purchase[] | null {
  switch (name) {
    case "two-days":
      return [
        [29, 540, "Birch Café", "dining"],
        [30, 4820, "Maple Market", "groceries"],
      ];
    case "ahead":
    case "growing":
    case "established":
      return DECEMBER;
    case "repair":
      return [...DECEMBER, REPAIR];
    default:
      return null;
  }
}
export function sumBy<Key extends string | number>(
  rows: Purchase[],
  key: (row: Purchase) => Key,
) {
  const sums = {} as Record<Key, number>;
  for (const row of rows) sums[key(row)] = (sums[key(row)] ?? 0) + row[1];
  return sums;
}

/** By the 30th it is $2,460.00. */
const sixMonths = {
  1: 125000,
  4: 9000,
  7: 14000,
  10: 18000,
  14: 22000,
  19: 20000,
  23: 16000,
  27: 12000,
  30: 10000,
};

const usual = {
  1: 150000,
  4: 12000,
  9: 31000,
  14: 28000,
  18: 25000,
  23: 40000,
  28: 26000,
};

function build({
  month = "2026-12",
  length = 31,
  through = 18 as number | null,
  spent = { 1: 150000, 3: 9000, 10: 21000, 16: 34000 } as Record<
    number,
    number
  >,
  pace: usually = usual as Record<number, number>,
  enough = true,
}): Pace {
  const compared = enough && through !== null;
  const mine = byDay(length, spent);
  const typical = byDay(length, usually);
  const days = mine.map((amount, index) => {
    const known = through !== null && index < through;
    return {
      day: `${month}-${String(index + 1).padStart(2, "0")}`,
      spent: known ? cents(amount) : null,
      usual: compared ? cents(typical[index]) : null,
      difference: known && enough ? cents(amount - typical[index]) : null,
    };
  });
  return {
    as_of: `${month}-${String(through ?? 5).padStart(2, "0")}T13:25:00Z`,
    currency: "USD",
    month,
    through: through === null ? null : days[through - 1].day,
    days,
    months: compared
      ? [
          { month: "2026-11", by_now: "2460.00", total: "3120.00" },
          { month: "2026-10", by_now: "2700.00", total: "3410.50" },
          { month: "2026-09", by_now: "2300.00", total: "3005.25" },
        ]
      : [],
    full_months: enough ? 3 : 1,
    needed_months: 3,
    ready_in: enough ? null : "2027-02",
    held_back_by: [],
    partial: false,
  };
}

export const FIXTURES = [
  "two-days",
  "growing",
  "ahead",
  "repair",
  "flat",
  "below",
  "above",
  "refunds",
  "february",
  "first",
  "new",
  "behind",
  "unknown",
  "empty",
  "loading",
  "failing",
  "old-api",
] as const;

export function pace(name: string): Pace | null {
  switch (name) {
    case "two-days":
      return {
        ...build({
          through: 30,
          spent: sumBy(purchasesOf(name)!, ([day]) => day),
          enough: false,
        }),
        full_months: 0,
        ready_in: "2027-04",
      };
    case "ahead":
    case "growing":
    case "established":
    case "repair":
      return {
        ...build({
          // One account is known for longer than the others.
          through: name === "ahead" ? 28 : 30,
          spent: sumBy(purchasesOf(name)!, ([day]) => day),
          pace: sixMonths,
        }),
        months: ["11", "10", "09", "08", "07", "06"].map((month, i) => ({
          month: "2026-" + month,
          by_now: cents(230000 + i * 6400),
          total: cents(236000 + i * 6400),
        })),
        full_months: 6,
      };
    case "flat":
      // Rent, and nothing since.
      return build({ spent: { 1: 150000 }, enough: false });
    case "above":
      return {
        ...build({ spent: { 1: 150000, 6: 60000, 15: 98000 } }),
        partial: true,
      };
    case "refunds":
      return build({ spent: { 1: 150000, 5: 40000, 11: -90000 } });
    case "february":
      return build({ month: "2027-02", length: 28, through: 28 });
    case "first":
      return build({ through: 1 });
    case "new":
      return build({ enough: false });
    case "behind":
      return {
        ...build({ through: 10 }),
        as_of: "2026-12-18T13:25:00Z",
        held_back_by: [CARD],
      };
    case "unknown":
      return { ...build({ through: null }), held_back_by: [CARD] };
    case "empty":
      return {
        ...build({ through: null, enough: false }),
        full_months: 0,
        ready_in: null,
      };
    case "failing":
    case "old-api":
      return null;
    default:
      return build({});
  }
}
