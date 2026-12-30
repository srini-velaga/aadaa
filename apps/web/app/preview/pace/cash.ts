import type { components } from "@finance/api-client";
import { CARD, CHECKING, purchasesOf, sumBy } from "./fixtures";

type Schema = components["schemas"];
type Period = Schema["BreakdownPeriod"];

/** In cents. */
type Month = {
  month: string;
  income: number;
  spent: Record<string, number>;
  late?: Period["late"];
  /** Nothing is known about it. */
  gap?: boolean;
};

const TODAY = "2026-12-30";
export const AS_OF = TODAY + "T13:25:00Z";

const october: Month = {
  month: "2026-10",
  income: 450000,
  spent: {
    housing: 125000,
    groceries: 57600,
    transport: 30000,
    dining: 25000,
    utilities: 10400,
  },
};
const november: Month = {
  month: "2026-11",
  income: 480000,
  spent: {
    housing: 125000,
    groceries: 47800,
    transport: 28400,
    dining: 21020,
    utilities: 8980,
  },
};
const december: Month = {
  month: "2026-12",
  income: 480000,
  spent: {
    housing: 125000,
    groceries: 41240,
    transport: 21000,
    dining: 18020,
    utilities: 8820,
  },
};

const cents = (value: number) => (value / 100).toFixed(2);
const next = (month: string, by = 1) => {
  const day = new Date(month + "-01");
  day.setUTCMonth(day.getUTCMonth() + by);
  return day.toISOString().slice(0, 7);
};

const categoriesOf = (name: string): Record<string, number> =>
  sumBy(purchasesOf(name)!, ([, , , category]) => category);

/** The months that are there, the oldest first. */
function months(name: string): Month[] {
  switch (name) {
    case "undone":
      return [];
    case "empty":
    case "importing":
      // Two purchases, and nothing about what came in.
      return [
        {
          month: "2026-12",
          income: 0,
          spent: { groceries: 4240, dining: 1120 },
          late: [
            { account_id: CARD, first: "2026-12-29" },
            { account_id: CHECKING, first: "2026-12-29" },
          ],
        },
      ];
    case "two-days":
      return [
        {
          month: "2026-12",
          income: 0,
          spent: categoriesOf(name),
          late: [{ account_id: CHECKING, first: "2026-12-29" }],
        },
      ];
    case "ahead":
    case "growing":
    case "repair":
      return [
        ...Array.from({ length: 4 }, (_, i) => ({
          ...october,
          month: next("2026-06", i),
        })),
        october,
        november,
        { ...december, spent: categoriesOf(name) },
      ];
    case "established":
      // A gap, a month with nothing spent, one with only a refund, and two alike.
      return [
        ...[235000, 224000, null, 0, -4000, 251000, 218600, 244000, 244000].map(
          (total, i): Month => ({
            month: next("2026-01", i),
            income: 480000,
            spent: total ? { groceries: total } : {},
            gap: total === null,
          }),
        ),
        october,
        november,
        { ...december, spent: categoriesOf(name) },
      ];
    case "missing":
      return [
        {
          month: "2026-11",
          income: 240000,
          spent: { groceries: 59240, dining: 30000 },
          late: [{ account_id: CARD, first: "2026-11-18" }],
        },
        december,
      ];
    case "overspent":
      return [
        october,
        { ...november, income: 180000 },
        { ...december, income: 180000 },
      ];
    case "even":
      return [october, november, { ...december, income: 214080 }];
    case "no-income":
      return [october, november, { ...december, income: 0 }];
    case "refunds":
      return [
        october,
        november,
        { ...december, spent: { ...december.spent, shopping: -30000 } },
      ];
    case "signup":
      // Signed up today, with two years of two accounts.
      return [
        ...Array.from({ length: 21 }, (_, i) => ({
          ...october,
          month: next("2025-01", i),
          spent: { ...october.spent, travel: 1000 * (i % 7) },
        })),
        october,
        november,
        december,
      ];
    default:
      return [october, november, december];
  }
}

const total = (spent: Month["spent"]) =>
  Object.values(spent).reduce((all, amount) => all + amount, 0);

export function breakdown(
  name: string,
  interval: Schema["Interval"],
): Schema["Breakdown"] {
  const groups = new Map<string, Month[]>();
  for (const each of months(name)) {
    const [year, month] = each.month.split("-");
    const label =
      interval === "month"
        ? each.month
        : interval === "year"
          ? year
          : `${year}-Q${Math.ceil(Number(month) / 3)}`;
    groups.set(label, [...(groups.get(label) ?? []), each]);
  }
  const sums = [...groups].map(([label, all]) => {
    const spent: Month["spent"] = {};
    for (const each of all)
      for (const [category, amount] of Object.entries(each.spent))
        spent[category] = (spent[category] ?? 0) + amount;
    const first =
      interval === "year"
        ? label + "-01"
        : interval === "quarter"
          ? `${label.slice(0, 4)}-${String(Number(label.at(-1)) * 3 - 2).padStart(2, "0")}`
          : label;
    return {
      label,
      spent,
      income: all.reduce((sum, each) => sum + each.income, 0),
      late: all.flatMap((each) => each.late ?? []),
      start: first + "-01",
      end: next(first, { month: 1, quarter: 3, year: 12 }[interval]) + "-01",
      // The years and quarters of before begin in the middle here.
      whole: all[0].month === first,
      gap: all.every((each) => each.gap),
    };
  });
  return {
    interval,
    currency: "USD",
    as_of: AS_OF,
    periods: sums.map((sum, i): Period => {
      const was = sums[i - 1];
      const before =
        was?.whole &&
        !was.gap &&
        !sum.gap &&
        !was.late.length &&
        !sum.late.length
          ? was
          : undefined;
      const net = sum.income - total(sum.spent);
      const newer = {
        income: before ? cents(before.income) : null,
        income_change: before ? cents(sum.income - before.income) : null,
        net_change: before
          ? cents(net - before.income + total(before.spent))
          : null,
      };
      const keys = new Set([
        ...Object.keys(sum.spent),
        ...Object.keys(before?.spent ?? {}),
      ]);
      return {
        period: sum.label,
        start: sum.start,
        end: sum.end,
        partial:
          !sum.whole ||
          sum.gap ||
          (!!purchasesOf(name) && i === sums.length - 1),
        income: sum.gap ? null : cents(sum.income),
        spending: sum.gap ? null : cents(total(sum.spent)),
        net: sum.gap ? null : cents(net),
        sources: sum.gap
          ? []
          : sum.income
            ? [{ name: "Synthetic Employer", amount: cents(sum.income) }]
            : [],
        categories: [...keys].map((category) => {
          const amount = sum.spent[category] ?? 0;
          const earlier = before && (before.spent[category] ?? 0);
          return {
            category,
            amount: cents(amount),
            before: earlier === undefined ? null : cents(earlier),
            change: earlier === undefined ? null : cents(amount - earlier),
          };
        }),
        before: before
          ? {
              period: before.label,
              end: sum.start,
              spending: cents(total(before.spent)),
              change: cents(total(sum.spent) - total(before.spent)),
              // An API from before RKI-252 has none of these.
              ...((name === "older-api" ? {} : newer) as typeof newer),
            }
          : null,
        late: (name === "older-api" ? undefined : sum.late) as Period["late"],
      };
    }),
  };
}

export function vendors(
  name: string,
  label: string,
  key: string,
): Schema["Vendors"] {
  const interval = label.includes("Q")
    ? "quarter"
    : label.includes("-")
      ? "month"
      : "year";
  const { periods } = breakdown(name, interval);
  const p = periods.find(({ period }) => period === label)!;
  const row = p.categories.find(({ category }) => category === key);
  const purchase = (amount: string, posted_on: string) => ({
    id: posted_on,
    account_id: CARD,
    merchant: "Maple Market",
    amount: amount.startsWith("-") ? amount.slice(1) : "-" + amount,
    posted_on,
    currency: "USD",
  });
  const transactions = row
    ? [
        purchase(row.amount, p.start),
        ...(row.before && p.before
          ? [purchase(row.before, p.before.period.slice(0, 7) + "-01")]
          : []),
      ]
    : [];
  return {
    as_of: AS_OF,
    currency: "USD",
    period: label,
    start: p.start,
    vendors: row
      ? [
          {
            ...row,
            name: "Maple Market",
            key: "maple market",
            transactions,
            count: transactions.length,
          },
        ]
      : [],
  };
}

/** The same purchases by merchant, or one merchant where there is no list of them. */
export function merchants(name: string, label: string): Schema["Merchants"] {
  const answer = { as_of: AS_OF, currency: "USD" as const, period: label };
  if (name === "older-api") return { ...answer, merchants: [] };
  const row = (day: string, id: string, merchant: string, amount: number) => ({
    id,
    account_id: CARD,
    merchant,
    amount: cents(-amount),
    posted_on: day,
    currency: "USD",
  });
  const mine = label === "2026-12" ? purchasesOf(name) : null;
  if (!mine) {
    const interval = label.includes("Q")
      ? "quarter"
      : label.includes("-")
        ? "month"
        : "year";
    const p = breakdown(name, interval).periods.find(
      ({ period }) => period === label,
    );
    const category = p?.categories[0];
    if (!p || !category || Number(category.amount) <= 0)
      return { ...answer, merchants: [] };
    // A refund, so that they are not all payments.
    const amount = Math.round(Number(category.amount) * 100);
    return {
      ...answer,
      merchants: [
        {
          name: "Maple Market",
          amount: category.amount,
          count: 2,
          categories: [category.category],
          transactions: [
            row(p.start.slice(0, 8) + "09", "refund", "Maple Market", -1000),
            row(p.start, "purchase", "Maple Market", amount + 1000),
          ],
        },
      ],
    };
  }
  const sums = sumBy(mine, ([, , merchant]) => merchant);
  return {
    ...answer,
    merchants: Object.entries(sums)
      .sort(([, one], [, other]) => other - one)
      .slice(0, 5)
      .map(([merchant, amount]) => {
        const theirs = mine.filter((each) => each[2] === merchant).reverse();
        return {
          name: merchant,
          amount: cents(amount),
          count: theirs.length,
          categories: [theirs[0][3] as Schema["Category"]],
          transactions: theirs.map(([day, spent]) =>
            row(
              `${label}-${String(day).padStart(2, "0")}`,
              merchant + day,
              merchant,
              spent,
            ),
          ),
        };
      }),
  };
}
