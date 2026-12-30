import type { Pace } from "../../components/spending/pace";

export const CARD = "00000000-0000-4000-8000-000000000001";
export const CHECKING = "00000000-0000-4000-8000-000000000002";
export const accounts = [
  { id: CARD, name: "Synthetic travel card" },
  { id: CHECKING, name: "Synthetic checking" },
];

const cents = (value: number) => (value / 100).toFixed(2);

/** Spent by the end of each day, from what was spent on some of them, in cents. */
function byDay(length: number, spent: Record<number, number>) {
  let total = 0;
  return Array.from({ length }, (_, index) => (total += spent[index + 1] ?? 0));
}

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
  enough = true,
}): Pace {
  const compared = enough && through !== null;
  const mine = byDay(length, spent);
  const typical = byDay(length, usual);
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
